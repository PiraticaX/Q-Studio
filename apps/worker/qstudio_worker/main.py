"""Q-Studio execution worker.

    python -m qstudio_worker.main

Claims queued jobs from PostgreSQL (``FOR UPDATE SKIP LOCKED``), runs each in an
isolated, resource-limited subprocess (see ``sandbox.py``), streams logs, honours
cancellation and timeouts, and persists results, usage and notifications.

PostgreSQL is used as the durable job queue: it gives transactional enqueueing
with the job record and needs no extra infrastructure.  Horizontal scaling is
done by running more worker tasks; SKIP LOCKED guarantees each job is claimed once.
"""
from __future__ import annotations

import json
import logging
import os
import signal
import socket
import sys
import threading
import time
import uuid
from pathlib import Path

from qstudio_api.config import Settings
from qstudio_api.db import Database, Json
from qstudio_api.security import SecretBox

from .sandbox import SandboxLimits, run_sandboxed

log = logging.getLogger("qstudio.worker")
WORKER_ID = os.environ.get("QSTUDIO_WORKER_ID") or f"{socket.gethostname()}-{os.getpid()}"
STOP = threading.Event()
TERMINAL_STATES = ("succeeded", "failed", "cancelled", "timed_out", "unknown")
# Worker pools: "simulation" claims local simulator jobs, "provider" submits and monitors
# external provider jobs. Defaults to both; deployments may run separate pools.
WORKER_ROLES = tuple(r.strip() for r in os.environ.get("QSTUDIO_WORKER_ROLES", "simulation,provider").split(",") if r.strip())


def _event(t, job, event_type, status=None, message=None, raw=None):
    t.execute("INSERT INTO job_events (job_id, workspace_id, event_type, status, raw_status, message) VALUES ($1,$2,$3,$4,$5,$6)",
              job["id"], job["workspace_id"], event_type, status, raw, message)


def claim(db: Database, roles: tuple[str, ...] | None = None, job_id: str | None = None) -> dict | None:
    """Claim the oldest queued job this worker may run (or one specific job, for operators and tests)."""
    roles = roles or WORKER_ROLES
    sim, prov = "simulation" in roles, "provider" in roles
    if not (sim or prov):
        return None
    with db.tx() as t:
        job = t.fetchone("""UPDATE execution_jobs SET status = 'provisioning', worker_id = $1, started_at = now(),
                              heartbeat_at = now(), attempts = attempts + 1
                            WHERE id = (SELECT id FROM execution_jobs WHERE status = 'queued' AND cancel_requested_at IS NULL
                                          AND provider_job_id IS NULL AND submission_started_at IS NULL
                                          AND (($2 AND provider_id = 'qstudio_local') OR ($3 AND mode = 'provider'))
                                          AND ($4::uuid IS NULL OR id = $4::uuid)
                                        ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
                            RETURNING *""", WORKER_ID, sim, prov, job_id)
        if job:
            _event(t, job, "provisioning", "provisioning", f"Claimed by worker {WORKER_ID}")
        return job


def recover_stale(db: Database, stale_seconds: int = 120) -> None:
    """Jobs whose worker died (no heartbeat) get an explicit terminal state (never silently re-run).

    * local simulation → ``failed`` / ``worker_lost``
    * provider job that never reached the provider (no submission marker) → ``failed`` / ``worker_lost``
    * provider job whose submission started but has no provider job id → ``unknown`` /
      ``submission_state_unknown`` (it may exist at the provider; it is never resubmitted)
    Provider jobs with a provider job id are leased by ``next_poll_at`` and resume automatically.
    """
    with db.tx() as t:
        rows = t.fetch("""UPDATE execution_jobs SET status = 'failed', error_code = 'worker_lost', finished_at = now(),
                            error_message = 'The worker processing this job stopped responding. Rerun the job.'
                          WHERE status IN ('provisioning','compiling','running','collecting') AND provider_id = 'qstudio_local'
                            AND heartbeat_at < now() - make_interval(secs => $1) RETURNING *""", stale_seconds)
        for j in rows:
            _event(t, j, "failed", "failed", "Worker heartbeat lost")
        rows = t.fetch("""UPDATE execution_jobs SET status = 'failed', error_code = 'worker_lost', finished_at = now(),
                            error_message = 'The worker stopped before this job was sent to the provider. Nothing was submitted; rerun the job.'
                          WHERE status IN ('provisioning','compiling') AND mode = 'provider' AND provider_job_id IS NULL
                            AND submission_started_at IS NULL
                            AND heartbeat_at < now() - make_interval(secs => $1) RETURNING *""", stale_seconds)
        for j in rows:
            _event(t, j, "failed", "failed", "Worker heartbeat lost before submission")
        rows = t.fetch("""UPDATE execution_jobs SET status = 'unknown', error_code = 'submission_state_unknown', finished_at = now(),
                            error_message = 'The worker stopped while submitting this job. It may exist at the provider; '
                                            'check the provider console before re-running. Q-Studio will not resubmit it.'
                          WHERE status IN ('provisioning','compiling') AND mode = 'provider' AND provider_job_id IS NULL
                            AND submission_started_at IS NOT NULL
                            AND heartbeat_at < now() - make_interval(secs => $1) RETURNING *""", stale_seconds)
        for j in rows:
            _event(t, j, "submission_unknown", "unknown", "Worker heartbeat lost during submission")


def fail_unhandled_job(db: Database, job: dict, phase: str, exc: Exception) -> None:
    """Persist an unexpected worker error instead of leaving a job active.

    This deliberately avoids the regular result/notification pipeline: it is
    the last-resort path for failures in that pipeline or before the sandbox
    begins.  The client receives a terminal state and a stable error code, and
    operators retain the exception class in the job log without copying a
    potentially sensitive exception message into user-visible fields.
    """
    error_code = "worker_internal_error"
    message = f"The execution worker stopped during {phase}. Rerun the job or contact support with this job ID."
    log.exception("job %s failed during %s", job["id"], phase)
    try:
        with db.tx() as t:
            current = t.fetchone("""SELECT status, mode, provider_job_id, submission_started_at
                                    FROM execution_jobs WHERE id = $1 FOR UPDATE""", job["id"])
            if not current or current["status"] in TERMINAL_STATES:
                return
            status = "failed"
            if current["mode"] == "provider" and current["provider_job_id"]:
                # The provider job exists; polling resumes it. Never mark it failed locally.
                t.execute("""INSERT INTO execution_logs (job_id, workspace_id, stream, line)
                             VALUES ($1,$2,'system',$3)""", job["id"], job["workspace_id"],
                          f"Worker exception during {phase}: {type(exc).__name__}; provider monitoring continues")
                return
            if current["mode"] == "provider" and current["submission_started_at"]:
                status, error_code = "unknown", "submission_state_unknown"
                message = ("The worker failed while submitting this job; it may exist at the provider. Check the "
                           "provider console before re-running. Q-Studio will not resubmit it.")
            t.execute("""UPDATE execution_jobs
                         SET status = $4, error_code = $2, error_message = $3,
                             finished_at = now(), heartbeat_at = now()
                         WHERE id = $1""", job["id"], error_code, message, status)
            _event(t, job, status, status, message)
            t.execute("""INSERT INTO execution_logs (job_id, workspace_id, stream, line)
                         VALUES ($1,$2,'system',$3)""", job["id"], job["workspace_id"],
                      f"Worker exception during {phase}: {type(exc).__name__}")
    except Exception:  # noqa: BLE001 - do not hide the original worker error
        log.exception("could not persist terminal failure for job %s", job["id"])


class LogSink:
    """Batches sandbox output lines into execution_logs (capped)."""

    MAX_LINES = 10_000
    MAX_LINE = 2000

    def __init__(self, db: Database, job: dict, redactions: list[str]):
        self.db, self.job, self.buf, self.count = db, job, [], 0
        self.lock = threading.Lock()
        self.redactions = [r for r in redactions if r and len(r) >= 4]
        self.truncated = False

    def write(self, stream: str, line: str) -> None:
        for r in self.redactions:
            line = line.replace(r, "•••redacted•••")
        with self.lock:
            if self.count >= self.MAX_LINES:
                self.truncated = True
                return
            self.count += 1
            self.buf.append((stream, line[: self.MAX_LINE]))

    def flush(self) -> None:
        with self.lock:
            batch, self.buf = self.buf, []
        if not batch:
            return
        with self.db.tx() as t:
            for stream, line in batch:
                t.execute("INSERT INTO execution_logs (job_id, workspace_id, stream, line) VALUES ($1,$2,$3,$4)",
                          self.job["id"], self.job["workspace_id"], stream, line)


def summarise(payload: dict) -> dict:
    r = payload.get("result") or {}
    s = {"ok": payload.get("ok"), "method": r.get("method"), "shots": r.get("shots"), "seed": r.get("seed"),
         "num_qubits": r.get("num_qubits"), "runtime_ms": r.get("runtime_ms"), "state_available": r.get("state_available"),
         "metrics": r.get("metrics"), "dynamic_circuit": r.get("dynamic_circuit"),
         "conversion_fidelity": (payload.get("conversion") or {}).get("fidelity")}
    if r.get("counts"):
        s["counts_top"] = dict(sorted(r["counts"].items(), key=lambda kv: -kv[1])[:32])
        s["distinct_outcomes"] = len(r["counts"])
    if r.get("observables"):
        s["observables"] = r["observables"]
    if payload.get("analysis"):
        s["analysis"] = payload["analysis"]
    if payload.get("variational"):
        v = payload["variational"]
        s["variational"] = {k: v.get(k) for k in ("energy", "exact_ground_energy", "error", "expected_cut", "max_cut",
                                                    "approximation_ratio", "final", "most_frequent") if k in v}
    if payload.get("native"):
        s["native"] = True
    return s


def finish(db: Database, settings: Settings, job: dict, status: str, payload: dict | None, error_code: str | None,
           error: str | None, runtime_ms: float | None, resources: dict, message: str | None = None) -> None:
    from qstudio_api.app_state import init, object_store
    init(settings)
    result_hash = None
    # Persist the execution outcome and result first.  Manifest, usage, and
    # notification records are important observability data, but must never
    # turn a successfully executed algorithm into ``worker_internal_error``
    # when an optional/late migration or a secondary table is unavailable.
    with db.tx() as t:
        cur = t.fetchone("SELECT status FROM execution_jobs WHERE id = $1 FOR UPDATE", job["id"])
        if cur["status"] in TERMINAL_STATES:
            return
        env = (payload or {}).get("environment") or {}
        t.execute("""UPDATE execution_jobs SET status = $2, error_code = $3, error_message = $4, runtime_ms = $5,
                     finished_at = now(), resources = $6, environment = $7 WHERE id = $1""",
                  job["id"], status, error_code, error, runtime_ms, Json(resources), Json(env))
        if payload is not None and (payload.get("ok") or payload.get("conversion")):
            raw = json.dumps(payload, default=str).encode()
            import hashlib
            h = "sha256:" + hashlib.sha256(raw).hexdigest()
            result_hash = h
            inline = len(raw) <= settings.inline_result_bytes
            key = None
            if not inline:
                key = f"ws/{job['workspace_id']}/results/{job['id']}.json"
                object_store().put(key, raw, "application/json")
            t.execute("""INSERT INTO execution_results (job_id, project_id, workspace_id, summary, payload, storage_key, payload_hash, size_bytes)
                         VALUES ($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT (job_id) DO NOTHING""",
                      job["id"], job["project_id"], job["workspace_id"], Json(summarise(payload)),
                      Json(payload) if inline else None, key, h, len(raw))
        if status == "succeeded" and payload is not None:
            t.execute("UPDATE execution_jobs SET result_state = 'collected' WHERE id = $1", job["id"])
        _event(t, job, status, status, error or message or (f"Finished in {runtime_ms:.0f} ms" if runtime_ms else "Finished"))

    # Secondary records are deliberately isolated from the core result
    # transaction.  A missing PQC provider/table/permission must be visible in
    # worker logs, but cannot roll back the user's result.
    try:
        from qstudio_api.crypto_agility import configured_manifest_keys, sign_manifest
        private_key, _public_key, configured_key_id = configured_manifest_keys()
        manifest = {
            "schema_version": 1,
            "job_id": str(job["id"]),
            "project_id": str(job["project_id"]),
            "workspace_id": str(job["workspace_id"]),
            "status": status,
            "provider_id": job.get("provider_id"),
            "backend": job.get("backend"),
            "framework": job.get("framework"),
            "source_hash": job.get("source_hash"),
            "circuit_hash": job.get("circuit_hash"),
            "parameters": (job.get("spec") or {}).get("parameters"),
            "seed": job.get("seed"),
            "environment": (payload or {}).get("environment") or {},
            "result_hash": result_hash,
        }
        signed = sign_manifest(manifest, private_key, configured_key_id or None)
        with db.tx() as t:
            t.execute("""INSERT INTO execution_manifests
                         (job_id, project_id, workspace_id, crypto_policy_version, manifest, manifest_hash,
                          signature_algorithm, key_id, signature, verification_status)
                         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
                         ON CONFLICT (job_id) DO UPDATE SET manifest = EXCLUDED.manifest,
                           manifest_hash = EXCLUDED.manifest_hash, signature_algorithm = EXCLUDED.signature_algorithm,
                           key_id = EXCLUDED.key_id, signature = EXCLUDED.signature,
                           verification_status = EXCLUDED.verification_status""",
                      job["id"], job["project_id"], job["workspace_id"], settings.crypto_policy_version,
                      Json(manifest), signed.manifest_hash, signed.signature_algorithm, signed.key_id,
                      signed.signature, signed.verification)
    except Exception:  # noqa: BLE001 - result durability takes precedence
        log.exception("job %s: could not persist execution manifest", job["id"])

    try:
        with db.tx() as t:
            if runtime_ms:
                t.execute("""INSERT INTO usage_records (organisation_id, workspace_id, user_id, meter, quantity, job_id)
                             VALUES ($1,$2,$3,'simulation_seconds',$4,$5)""", job["organisation_id"], job["workspace_id"],
                          job["submitted_by"], runtime_ms / 1000.0, job["id"])
            title = {"succeeded": "Job completed", "failed": "Job failed", "cancelled": "Job cancelled",
                     "timed_out": "Job timed out", "unknown": "Job outcome unknown"}[status]
            t.execute("""INSERT INTO notifications (user_id, workspace_id, kind, title, body, link, dedupe_key)
                         VALUES ($1,$2,'job',$3,$4,$5,$6) ON CONFLICT DO NOTHING""", job["submitted_by"], job["workspace_id"],
                      title, (error or f"{job['kind']} on {job['backend']}")[:300],
                      f"/app/projects/{job['project_id']}/jobs/{job['id']}", f"job-{job['id']}-{status}")
            t.execute("""INSERT INTO audit_logs (actor_user_id, workspace_id, action, target_type, target_id, outcome, details)
                         VALUES ($1,$2,'job.finished','job',$3,$4,$5)""", job["submitted_by"], job["workspace_id"], str(job["id"]),
                      "success" if status == "succeeded" else "failure", Json({"status": status, "worker": WORKER_ID}))
    except Exception:  # noqa: BLE001 - secondary accounting must not fail a job
        log.exception("job %s: could not persist usage/notification/audit records", job["id"])


def process_local(db: Database, settings: Settings, job: dict, limits: SandboxLimits) -> None:
    spec = dict(job["spec"])
    spec.pop("credential_id", None)
    if job["kind"] == "algorithm":
        from qstudio_quantum.algorithms import LIBRARY
        a = LIBRARY.get(spec.get("algorithm_id") or "")
        spec["algorithm_variational"] = bool(a and a.variational)
    with db.tx() as t:
        t.execute("UPDATE execution_jobs SET status = 'running', heartbeat_at = now() WHERE id = $1", job["id"])
        _event(t, job, "running", "running", f"Sandbox started (cpu {limits.cpu_seconds}s, memory {limits.memory_mb} MB, "
                                             f"wall {job['timeout_seconds']}s)")
    sink = LogSink(db, job, [])

    def cancelled() -> bool:
        with db.tx(readonly=True) as t:
            row = t.fetchone("SELECT cancel_requested_at FROM execution_jobs WHERE id = $1", job["id"])
        with db.tx() as t:
            t.execute("UPDATE execution_jobs SET heartbeat_at = now() WHERE id = $1", job["id"])
        sink.flush()
        return bool(row and row["cancel_requested_at"])

    lim = SandboxLimits(cpu_seconds=min(limits.cpu_seconds, job["timeout_seconds"]), memory_mb=limits.memory_mb,
                        wall_seconds=job["timeout_seconds"], max_output_bytes=limits.max_output_bytes)
    out = run_sandboxed(spec, lim, on_line=sink.write, should_cancel=cancelled)
    sink.flush()
    if sink.truncated:
        sink.write("system", f"Log truncated after {LogSink.MAX_LINES} lines")
        sink.flush()
    res = {"cpu_seconds": out.cpu_seconds, "max_rss_kb": out.max_rss_kb, "wall_ms": out.wall_ms, "exit_code": out.exit_code,
           "sandbox": out.isolation}
    payload = out.result
    if out.outcome == "cancelled":
        finish(db, settings, job, "cancelled", None, "cancelled", "Cancelled by user; the sandbox process was terminated",
               out.wall_ms, res)
    elif out.outcome == "timeout":
        finish(db, settings, job, "timed_out", None, "timeout", f"Exceeded the {job['timeout_seconds']} s limit", out.wall_ms, res)
    elif out.outcome == "killed":
        finish(db, settings, job, "failed", payload, "resource_limit", out.message, out.wall_ms, res)
    elif payload and payload.get("ok"):
        rt = (payload.get("result") or {}).get("runtime_ms") or payload.get("sandbox_runtime_ms")
        finish(db, settings, job, "succeeded", payload, None, None, rt, res)
    else:
        err = (payload or {}).get("error") or out.message or "Execution failed"
        finish(db, settings, job, "failed", payload, (payload or {}).get("error_code") or "execution_error", err,
               out.wall_ms, res)


# ======================================================================= providers
# Provider jobs are a database-driven state machine, so no worker blocks for the
# lifetime of a hardware job and a worker restart never loses or duplicates one:
#
#   queued ─claim→ provisioning ─submit (once)→ submitted ─poll→ running ─poll→ collecting
#   collecting ─fetch_result ok→ succeeded           (result_state = collected)
#   collecting ─fetch_result fails→ unknown          (result_state = retrieval_failed,
#                                                     error_code = result_retrieval_failed)
#   unknown/retrieval_failed ─user retry→ collecting ─… (results only; never re-submitted)
#
# ``submission_started_at`` is written (write-once) *before* the provider call. A job that
# has it but no provider_job_id may or may not exist at the provider and is moved to
# ``unknown`` (``submission_state_unknown``) — it is never submitted a second time.

PROVIDER_POLL_SECONDS = float(os.environ.get("QSTUDIO_PROVIDER_POLL_SECONDS", "15"))
PROVIDER_LEASE_SECONDS = float(os.environ.get("QSTUDIO_PROVIDER_LEASE_SECONDS", "120"))
PROVIDER_MONITOR_HOURS = float(os.environ.get("QSTUDIO_PROVIDER_MONITOR_HOURS", "72"))
MAX_AUTOMATIC_COLLECTION_ATTEMPTS = int(os.environ.get("QSTUDIO_COLLECTION_ATTEMPTS", "3"))


def load_credentials(db: Database, settings: Settings, credential_id: str | None) -> tuple[dict, list[str]] | None:
    """Decrypt a provider connection for this job. Returns (fields, secret values) or None if revoked."""
    if not credential_id:
        return None
    with db.tx() as t:
        cred = t.fetchone("SELECT * FROM provider_credentials WHERE id = $1::uuid AND revoked_at IS NULL", credential_id)
    if not cred:
        return None
    creds = dict(cred["public_fields"] or {})
    secrets: list[str] = []
    if cred["secret_ciphertext"]:
        secret = json.loads(SecretBox(settings.secret_key).decrypt(bytes(cred["secret_ciphertext"]), str(cred["id"]).encode()))
        creds.update(secret)
        secrets = [v for v in secret.values() if isinstance(v, str)]
    creds["_connection_id"] = str(cred["id"])
    return creds, secrets


def _safe(msg: str, secrets: list[str]) -> str:
    from qstudio_quantum.providers import redact_text
    return redact_text(str(msg), secrets)[:1000]


def _provider_terminal(db: Database, job: dict, status: str, error_code: str, message: str,
                       raw_status: str | None = None, result_state: str | None = None, event: str | None = None) -> bool:
    """Move a provider job to a terminal non-success state (never 'succeeded'). Returns False if already terminal."""
    with db.tx() as t:
        cur = t.fetchone("SELECT status FROM execution_jobs WHERE id = $1 FOR UPDATE", job["id"])
        if not cur or cur["status"] in TERMINAL_STATES:
            return False
        t.execute("""UPDATE execution_jobs SET status = $2, error_code = $3, error_message = $4, finished_at = now(),
                     heartbeat_at = now(), raw_status = coalesce($5, raw_status), next_poll_at = NULL,
                     result_state = coalesce($6, result_state) WHERE id = $1""",
                  job["id"], status, error_code, message, raw_status, result_state)
        _event(t, job, event or status, status, message, raw_status)
        title = {"failed": "Hardware job failed", "cancelled": "Hardware job cancelled", "unknown": "Hardware job needs attention",
                 "timed_out": "Hardware job timed out"}[status]
        t.execute("""INSERT INTO notifications (user_id, workspace_id, kind, title, body, link, dedupe_key)
                     VALUES ($1,$2,'job',$3,$4,$5,$6) ON CONFLICT DO NOTHING""", job["submitted_by"], job["workspace_id"],
                  title, message[:300], f"/app/projects/{job['project_id']}/jobs/{job['id']}",
                  f"job-{job['id']}-{status}-{error_code}")
        t.execute("""INSERT INTO audit_logs (actor_user_id, workspace_id, action, target_type, target_id, outcome, details)
                     VALUES ($1,$2,'job.finished','job',$3,'failure',$4)""", job["submitted_by"], job["workspace_id"],
                  str(job["id"]), Json({"status": status, "error_code": error_code, "worker": WORKER_ID,
                                        "provider_job_id": job.get("provider_job_id")}))
    return True


def process_provider(db: Database, settings: Settings, job: dict) -> None:
    """Submit a claimed provider job exactly once, then hand it to the polling loop."""
    from qstudio_quantum.providers import ProviderError, ResultContractError, get_adapter, measurement_map
    from qstudio_quantum.qsir import Circuit
    spec = job["spec"]
    loaded = load_credentials(db, settings, spec.get("credential_id"))
    if loaded is None:
        _provider_terminal(db, job, "failed", "credential_missing", "Provider connection was revoked before submission")
        return
    creds, secrets = loaded
    try:
        adapter = get_adapter(job["provider_id"])
    except ProviderError as e:
        _provider_terminal(db, job, "failed", e.code, str(e))
        return
    circuit = Circuit.from_dict(spec["circuit"])
    if spec.get("parameter_bindings"):
        circuit.parameters = {**circuit.parameters, **spec["parameter_bindings"]}
    cmap = measurement_map(circuit)
    with db.tx() as t:
        marked = t.fetchone("""UPDATE execution_jobs SET status = 'compiling', submission_started_at = now(),
                                 heartbeat_at = now(), worker_id = $2
                               WHERE id = $1 AND provider_job_id IS NULL AND submission_started_at IS NULL
                                 AND status = 'provisioning' AND cancel_requested_at IS NULL RETURNING id""",
                            job["id"], WORKER_ID)
        if not marked:
            row = t.fetchone("SELECT status, cancel_requested_at, submission_started_at FROM execution_jobs WHERE id = $1", job["id"])
            if row and row["cancel_requested_at"] and row["submission_started_at"] is None and row["status"] not in TERMINAL_STATES:
                t.execute("""UPDATE execution_jobs SET status = 'cancelled', error_code = 'cancelled', finished_at = now(),
                             error_message = 'Cancelled before submission; nothing was sent to the provider.' WHERE id = $1""",
                          job["id"])
                _event(t, job, "cancelled", "cancelled", "Cancelled before submission; nothing was sent to the provider")
            return  # already attempted (or cancelled): never submit twice
        _event(t, job, "backend_selected", "compiling", f"Submitting to {job['provider_id']} backend {job['backend']}")
    try:
        sub = adapter.submit(creds, job["backend"], circuit, job["shots"],
                             {"idempotency_key": str(job["id"]), "seed": job["seed"]})
    except ProviderError as e:
        # The provider refused the request (or the SDK is missing): nothing ran. Never retried automatically.
        _provider_terminal(db, job, "failed", e.code, _safe(f"Submission rejected: {e}", secrets), event="submission_rejected")
        return
    except ResultContractError as e:
        _provider_terminal(db, job, "failed", "invalid_program", _safe(str(e), secrets), event="submission_rejected")
        return
    except Exception as e:  # noqa: BLE001 - network failure mid-request: the provider may have accepted it
        log.warning("submission outcome unknown for job %s: %s", job["id"], type(e).__name__)
        _provider_terminal(db, job, "unknown", "submission_state_unknown",
                           f"The submission request failed ({type(e).__name__}) and it is unknown whether the provider "
                           "accepted it. Check the provider console before re-running; Q-Studio will not resubmit.",
                           event="submission_unknown")
        return
    meta = {"submission": {"provider_job_id": sub.provider_job_id, "raw_status": sub.raw_status,
                           "measurement_map": {str(k): v for k, v in cmap.items()} if cmap is not None else None,
                           "num_clbits": circuit.num_clbits, "submitted_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                           "adapter_metadata": sub.metadata, "worker": WORKER_ID}}
    with db.tx() as t:
        t.execute("""UPDATE execution_jobs SET status = 'submitted', provider_job_id = $2, raw_status = $3,
                     submitted_at = now(), heartbeat_at = now(), result_state = 'pending',
                     next_poll_at = now() + make_interval(secs => $4),
                     provider_metadata = provider_metadata || $5::jsonb WHERE id = $1""",
                  job["id"], sub.provider_job_id, sub.raw_status, PROVIDER_POLL_SECONDS, Json(meta))
        job["provider_job_id"] = sub.provider_job_id
        _event(t, job, "provider_submitted", "submitted", f"Accepted by provider as {sub.provider_job_id}", sub.raw_status)
        t.execute("""INSERT INTO usage_records (organisation_id, workspace_id, user_id, meter, quantity, job_id)
                     VALUES ($1,$2,$3,'hardware_tasks',1,$4)""", job["organisation_id"], job["workspace_id"],
                  job["submitted_by"], job["id"])


def claim_provider_poll(db: Database, job_id: str | None = None) -> dict | None:
    """Lease one provider job that is due for a status check or result collection."""
    with db.tx() as t:
        return t.fetchone("""UPDATE execution_jobs SET next_poll_at = now() + make_interval(secs => $2), worker_id = $1,
                               heartbeat_at = now(), poll_count = poll_count + 1
                             WHERE id = (SELECT id FROM execution_jobs
                                         WHERE mode = 'provider' AND provider_job_id IS NOT NULL
                                           AND status IN ('submitted','running','collecting') AND next_poll_at <= now()
                                           AND ($3::uuid IS NULL OR id = $3::uuid)
                                         ORDER BY next_poll_at FOR UPDATE SKIP LOCKED LIMIT 1)
                             RETURNING *""", WORKER_ID, PROVIDER_LEASE_SECONDS, job_id)


def poll_provider_jobs(db: Database, settings: Settings, max_jobs: int = 10, job_id: str | None = None) -> int:
    n = 0
    while n < max_jobs and not STOP.is_set():
        job = claim_provider_poll(db, job_id)
        if not job:
            break
        n += 1
        try:
            poll_one(db, settings, job)
        except Exception as exc:  # noqa: BLE001 - keep the provider job recoverable; never fabricate an outcome
            log.exception("poll failed for job %s", job["id"])
            with db.tx() as t:
                t.execute("""INSERT INTO execution_logs (job_id, workspace_id, stream, line) VALUES ($1,$2,'system',$3)""",
                          job["id"], job["workspace_id"], f"Provider poll error: {type(exc).__name__}")
    return n


def _reschedule(db: Database, job: dict, seconds: float) -> None:
    with db.tx() as t:
        t.execute("UPDATE execution_jobs SET next_poll_at = now() + make_interval(secs => $2) WHERE id = $1",
                  job["id"], seconds)


def poll_one(db: Database, settings: Settings, job: dict) -> None:
    from qstudio_quantum.providers import ProviderError, get_adapter
    loaded = load_credentials(db, settings, job["spec"].get("credential_id"))
    if loaded is None:
        _provider_terminal(db, job, "unknown", "credential_revoked",
                           f"The provider connection was revoked while provider job {job['provider_job_id']} was active. "
                           "Its outcome is unknown to Q-Studio; check the provider console.")
        return
    creds, secrets = loaded
    adapter = get_adapter(job["provider_id"])

    if job["status"] == "collecting" and job["result_state"] == "pending":
        collect_result(db, settings, job, adapter, creds, secrets)
        return

    if job["cancel_requested_at"]:
        try:
            adapter.cancel(creds, job["provider_job_id"])
        except ProviderError as e:
            with db.tx() as t:
                _event(t, job, "cancel_failed", job["status"], _safe(f"Provider cancellation failed: {e}", secrets))
                t.execute("UPDATE execution_jobs SET cancel_requested_at = NULL WHERE id = $1", job["id"])
            _reschedule(db, job, PROVIDER_POLL_SECONDS)
            return
        _provider_terminal(db, job, "cancelled", "cancelled",
                           "Cancelled by user; cancellation was accepted by the provider. Work already performed "
                           "may still be billed by the provider.", result_state="none")
        return

    deadline = job["submitted_at"] or job["created_at"]
    if deadline and (time.time() - deadline.timestamp()) > PROVIDER_MONITOR_HOURS * 3600:
        _provider_terminal(db, job, "unknown", "monitoring_window_expired",
                           f"The provider had not reported a final state after {PROVIDER_MONITOR_HOURS:g} h. "
                           f"Check provider job {job['provider_job_id']} in the provider console.")
        return

    try:
        st = adapter.status(creds, job["provider_job_id"])
    except ProviderError as e:
        if e.retryable:
            with db.tx() as t:
                _event(t, job, "provider_progress", job["status"], _safe(f"Status check deferred: {e}", secrets))
            _reschedule(db, job, min(PROVIDER_POLL_SECONDS * 4, 300))
            return
        _provider_terminal(db, job, "unknown", e.code,
                           _safe(f"Status could not be read ({e}). The provider job may still be running; "
                                 "check the provider console.", secrets))
        return

    with db.tx() as t:
        changed = st.raw_status != job["raw_status"]
        new = st.status if st.status in ("submitted", "running", "collecting") else job["status"]
        t.execute("""UPDATE execution_jobs SET status = $2, raw_status = $3, heartbeat_at = now(),
                     provider_metadata = provider_metadata || jsonb_build_object('last_status', $4::jsonb)
                     WHERE id = $1""", job["id"], new, st.raw_status,
                  Json({"raw_status": st.raw_status, "metadata": st.metadata,
                        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
        if changed:
            detail = ", ".join(f"{k}={v}" for k, v in st.metadata.items() if k in ("queue_position", "queue", "reason"))
            _event(t, job, "provider_progress", new, _safe(f"Provider reports {st.raw_status}" + (f" ({detail})" if detail else ""),
                                                          secrets), st.raw_status)
    job.update(status=new, raw_status=st.raw_status)

    if st.status == "failed":
        reason = st.metadata.get("failure_reason") or st.metadata.get("reason") or st.raw_status
        _provider_terminal(db, job, "failed", "provider_failed", _safe(f"Provider reported failure: {reason}", secrets),
                           st.raw_status, "none")
    elif st.status == "cancelled":
        _provider_terminal(db, job, "cancelled", "provider_cancelled", f"Provider reported {st.raw_status}",
                           st.raw_status, "none")
    elif st.status == "collecting":
        collect_result(db, settings, job, adapter, creds, secrets)
    elif st.status == "unknown":
        _reschedule(db, job, PROVIDER_POLL_SECONDS)
    else:
        _reschedule(db, job, PROVIDER_POLL_SECONDS)


def collect_result(db: Database, settings: Settings, job: dict, adapter, creds: dict, secrets: list[str],
                   trigger: str = "automatic") -> str:
    """Retrieve, normalise and store provider results. Idempotent; at most one collection in flight.

    Returns 'collected', 'retrying', 'failed' or 'skipped'.
    """
    from qstudio_quantum.providers import ProviderError, ResultContractError
    with db.tx() as t:
        cur = t.fetchone("SELECT * FROM execution_jobs WHERE id = $1 FOR UPDATE", job["id"])
        if cur["status"] in TERMINAL_STATES or cur["result_state"] == "collected":
            return "skipped"
        if t.fetchval("SELECT 1 FROM execution_results WHERE job_id = $1", job["id"]):
            return "skipped"
        # release attempts orphaned by a dead worker
        t.execute("""UPDATE result_collection_attempts SET outcome = 'abandoned', finished_at = now()
                     WHERE job_id = $1 AND outcome = 'in_progress'
                       AND started_at < now() - make_interval(secs => $2)""", job["id"], PROVIDER_LEASE_SECONDS)
        if t.fetchval("SELECT 1 FROM result_collection_attempts WHERE job_id = $1 AND outcome = 'in_progress'", job["id"]):
            return "skipped"
        attempt = (t.fetchval("SELECT coalesce(max(attempt), 0) FROM result_collection_attempts WHERE job_id = $1", job["id"]) or 0) + 1
        requested = cur["provider_metadata"].get("collection_request") or {}
        trig = "user_retry" if requested.get("pending") else trigger
        attempt_id = t.fetchval("""INSERT INTO result_collection_attempts (job_id, workspace_id, attempt, trigger_kind,
                                     requested_by, worker_id, raw_status) VALUES ($1,$2,$3,$4,$5::uuid,$6,$7) RETURNING id""",
                                job["id"], job["workspace_id"], attempt, trig, requested.get("user_id"), WORKER_ID,
                                cur["raw_status"])
        t.execute("""UPDATE execution_jobs SET status = 'collecting', collection_attempts = collection_attempts + 1,
                     heartbeat_at = now(), provider_metadata = provider_metadata - 'collection_request' WHERE id = $1""",
                  job["id"])
        _event(t, job, "result_collection_started", "collecting", f"Retrieving results (attempt {attempt})", cur["raw_status"])
    sub = (cur["provider_metadata"] or {}).get("submission") or {}
    cmap = sub.get("measurement_map")
    context = {"backend": job["backend"], "shots": job["shots"], "num_clbits": sub.get("num_clbits"),
               "measurement_map": {int(k): int(v) for k, v in cmap.items()} if cmap else None}
    error: tuple[str, str, bool] | None = None
    result = None
    try:
        result = adapter.fetch_result(creds, job["provider_job_id"], context)
    except ProviderError as e:
        error = (e.code, _safe(str(e), secrets), e.retryable)
    except ResultContractError as e:
        error = ("result_format_invalid", _safe(f"Provider result could not be normalised: {e}", secrets), False)
    except Exception as e:  # noqa: BLE001
        error = ("result_retrieval_error", f"{type(e).__name__} while retrieving results", True)

    if result is not None:
        payload = {"ok": True, "result": result,
                   "environment": {"provider_id": job["provider_id"], "backend": job["backend"],
                                   "provider_job_id": job["provider_job_id"], "adapter_support":
                                   adapter.info.support, "verified_live": adapter.info.verified_live,
                                   "worker": WORKER_ID, "result_schema": result.get("schema")}}
        with db.tx() as t:
            t.execute("""UPDATE result_collection_attempts SET outcome = 'succeeded', finished_at = now() WHERE id = $1""",
                      attempt_id)
            t.execute("UPDATE execution_jobs SET result_state = 'collected', next_poll_at = NULL WHERE id = $1", job["id"])
            _event(t, job, "result_collected", "collecting",
                   f"Results retrieved ({result.get('shots_observed') or 'probabilities'} shots observed)", job["raw_status"])
        finish(db, settings, job, "succeeded", payload, None, None, None, {"provider": True})
        return "collected"

    code, msg, retryable = error
    with db.tx() as t:
        t.execute("""UPDATE result_collection_attempts SET outcome = 'failed', finished_at = now(), error_code = $2,
                     error_message = $3 WHERE id = $1""", attempt_id, code, msg)
    if retryable and trig == "automatic" and attempt < MAX_AUTOMATIC_COLLECTION_ATTEMPTS:
        with db.tx() as t:
            _event(t, job, "result_retrieval_failed", "collecting", f"{msg} — retrying result retrieval", job["raw_status"])
            t.execute("UPDATE execution_jobs SET next_poll_at = now() + make_interval(secs => $2) WHERE id = $1",
                      job["id"], PROVIDER_POLL_SECONDS * attempt)
        return "retrying"
    _provider_terminal(db, job, "unknown", "result_retrieval_failed",
                       f"The provider reports {job['raw_status'] or 'completion'}, but results could not be retrieved: "
                       f"{msg}. The provider job ({job['provider_job_id']}) is unchanged; use \"Retry result retrieval\".",
                       job["raw_status"], "retrieval_failed", event="result_retrieval_failed")
    return "failed"


def run_forever() -> None:
    logging.basicConfig(level=os.environ.get("QSTUDIO_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings()
    dsn = os.environ.get("WORKER_DATABASE_URL") or settings.database_url
    db = Database(dsn, max_connections=4, application_name="qstudio-worker")
    limits = SandboxLimits(cpu_seconds=int(os.environ.get("QSTUDIO_SANDBOX_CPU_SECONDS", "300")),
                           memory_mb=int(os.environ.get("QSTUDIO_SANDBOX_MEMORY_MB", "2048")),
                           wall_seconds=600, max_output_bytes=int(os.environ.get("QSTUDIO_SANDBOX_MAX_OUTPUT", str(2 * 1024 * 1024))))
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    signal.signal(signal.SIGINT, lambda *_: STOP.set())
    hb = Path(os.environ.get("QSTUDIO_WORKER_HEARTBEAT_FILE", "/tmp/qstudio-worker.heartbeat"))
    log.info("worker %s started (roles: %s)", WORKER_ID, ",".join(WORKER_ROLES))
    last_recover = 0.0
    while not STOP.is_set():
        try:
            hb.write_text(str(time.time()))
            if time.time() - last_recover > 60:
                recover_stale(db)
                last_recover = time.time()
            polled = poll_provider_jobs(db, settings) if "provider" in WORKER_ROLES else 0
            job = claim(db)
            if not job:
                if not polled:
                    STOP.wait(float(os.environ.get("QSTUDIO_WORKER_POLL_SECONDS", "0.5")))
                continue
            log.info("job %s claimed (%s/%s)", job["id"], job["provider_id"], job["backend"])
            try:
                if job["provider_id"] == "qstudio_local":
                    process_local(db, settings, job, limits)
                else:
                    process_provider(db, settings, job)
            except Exception as exc:  # noqa: BLE001 - a job must never be left active after a worker error
                fail_unhandled_job(db, job, "execution", exc)
        except Exception:  # noqa: BLE001
            log.exception("worker loop error")
            STOP.wait(2)
    db.close()
    log.info("worker %s stopped", WORKER_ID)


if __name__ == "__main__":
    run_forever()
    _ = uuid
    sys.exit(0)
