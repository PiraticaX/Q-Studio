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


def _event(t, job, event_type, status=None, message=None, raw=None):
    t.execute("INSERT INTO job_events (job_id, workspace_id, event_type, status, raw_status, message) VALUES ($1,$2,$3,$4,$5,$6)",
              job["id"], job["workspace_id"], event_type, status, raw, message)


def claim(db: Database) -> dict | None:
    with db.tx() as t:
        job = t.fetchone("""UPDATE execution_jobs SET status = 'provisioning', worker_id = $1, started_at = now(),
                              heartbeat_at = now(), attempts = attempts + 1
                            WHERE id = (SELECT id FROM execution_jobs WHERE status = 'queued' AND cancel_requested_at IS NULL
                                        ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1)
                            RETURNING *""", WORKER_ID)
        if job:
            _event(t, job, "provisioning", "provisioning", f"Claimed by worker {WORKER_ID}")
        return job


def recover_stale(db: Database, stale_seconds: int = 120) -> None:
    """Jobs whose worker died (no heartbeat) are failed with an explicit reason (never silently re-run)."""
    with db.tx() as t:
        rows = t.fetch("""UPDATE execution_jobs SET status = 'failed', error_code = 'worker_lost', finished_at = now(),
                            error_message = 'The worker processing this job stopped responding. Rerun the job.'
                          WHERE status IN ('provisioning','compiling','running','collecting') AND provider_id = 'qstudio_local'
                            AND heartbeat_at < now() - make_interval(secs => $1) RETURNING *""", stale_seconds)
        for j in rows:
            _event(t, j, "failed", "failed", "Worker heartbeat lost")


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
            current = t.fetchone("SELECT status FROM execution_jobs WHERE id = $1 FOR UPDATE", job["id"])
            if not current or current["status"] in ("succeeded", "failed", "cancelled", "timed_out", "unknown"):
                return
            t.execute("""UPDATE execution_jobs
                         SET status = 'failed', error_code = $2, error_message = $3,
                             finished_at = now(), heartbeat_at = now()
                         WHERE id = $1""", job["id"], error_code, message)
            _event(t, job, "failed", "failed", message)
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
           error: str | None, runtime_ms: float | None, resources: dict) -> None:
    from qstudio_api.app_state import init, object_store
    init(settings)
    with db.tx() as t:
        cur = t.fetchone("SELECT status FROM execution_jobs WHERE id = $1 FOR UPDATE", job["id"])
        if cur["status"] in ("succeeded", "failed", "cancelled", "timed_out", "unknown"):
            return
        env = (payload or {}).get("environment") or {}
        t.execute("""UPDATE execution_jobs SET status = $2, error_code = $3, error_message = $4, runtime_ms = $5,
                     finished_at = now(), resources = $6, environment = $7 WHERE id = $1""",
                  job["id"], status, error_code, error, runtime_ms, Json(resources), Json(env))
        if payload is not None and (payload.get("ok") or payload.get("conversion")):
            raw = json.dumps(payload, default=str).encode()
            import hashlib
            h = "sha256:" + hashlib.sha256(raw).hexdigest()
            inline = len(raw) <= settings.inline_result_bytes
            key = None
            if not inline:
                key = f"ws/{job['workspace_id']}/results/{job['id']}.json"
                object_store().put(key, raw, "application/json")
            t.execute("""INSERT INTO execution_results (job_id, project_id, workspace_id, summary, payload, storage_key, payload_hash, size_bytes)
                         VALUES ($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT (job_id) DO NOTHING""",
                      job["id"], job["project_id"], job["workspace_id"], Json(summarise(payload)),
                      Json(payload) if inline else None, key, h, len(raw))
        _event(t, job, status, status, error or f"Finished in {runtime_ms or 0:.0f} ms")
        if runtime_ms:
            t.execute("""INSERT INTO usage_records (organisation_id, workspace_id, user_id, meter, quantity, job_id)
                         VALUES ($1,$2,$3,'simulation_seconds',$4,$5)""", job["organisation_id"], job["workspace_id"],
                      job["submitted_by"], runtime_ms / 1000.0, job["id"])
        title = {"succeeded": "Job completed", "failed": "Job failed", "cancelled": "Job cancelled",
                 "timed_out": "Job timed out"}[status]
        t.execute("""INSERT INTO notifications (user_id, workspace_id, kind, title, body, link, dedupe_key)
                     VALUES ($1,$2,'job',$3,$4,$5,$6) ON CONFLICT DO NOTHING""", job["submitted_by"], job["workspace_id"],
                  title, (error or f"{job['kind']} on {job['backend']}")[:300],
                  f"/app/projects/{job['project_id']}/jobs/{job['id']}", f"job-{job['id']}-{status}")
        t.execute("""INSERT INTO audit_logs (actor_user_id, workspace_id, action, target_type, target_id, outcome, details)
                     VALUES ($1,$2,'job.finished','job',$3,$4,$5)""", job["submitted_by"], job["workspace_id"], str(job["id"]),
                  "success" if status == "succeeded" else "failure", Json({"status": status, "worker": WORKER_ID}))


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


def process_provider(db: Database, settings: Settings, job: dict) -> None:
    """External hardware: submit through the provider adapter and poll status. Requires real credentials."""
    from qstudio_quantum.providers import ProviderError, get_adapter
    from qstudio_quantum.qsir import Circuit
    spec = job["spec"]
    with db.tx() as t:
        cred = t.fetchone("SELECT * FROM provider_credentials WHERE id = $1::uuid AND revoked_at IS NULL", spec.get("credential_id"))
    if not cred:
        finish(db, settings, job, "failed", None, "credential_missing", "Provider connection was revoked", None, {})
        return
    creds = dict(cred["public_fields"] or {})
    if cred["secret_ciphertext"]:
        creds.update(json.loads(SecretBox(settings.secret_key).decrypt(bytes(cred["secret_ciphertext"]), str(cred["id"]).encode())))
    adapter = get_adapter(job["provider_id"])
    with db.tx() as t:
        t.execute("UPDATE execution_jobs SET status = 'compiling', heartbeat_at = now() WHERE id = $1", job["id"])
        _event(t, job, "compiling", "compiling", f"Preparing submission for {job['provider_id']}/{job['backend']}")
    try:
        sub = adapter.submit(creds, job["backend"], Circuit.from_dict(spec["circuit"]), job["shots"],
                             {"idempotency_key": str(job["id"])})
    except ProviderError as e:
        finish(db, settings, job, "failed", None, e.code, str(e), None, {})
        return
    except Exception as e:  # noqa: BLE001
        finish(db, settings, job, "failed", None, "provider_error", f"{type(e).__name__}: submission failed", None, {})
        return
    with db.tx() as t:
        t.execute("""UPDATE execution_jobs SET status = 'submitted', provider_job_id = $2, raw_status = $3, heartbeat_at = now()
                     WHERE id = $1""", job["id"], sub.provider_job_id, sub.raw_status)
        _event(t, job, "submitted", "submitted", f"Provider job {sub.provider_job_id}", sub.raw_status)
    deadline = time.time() + max(job["timeout_seconds"], 3600)
    while time.time() < deadline and not STOP.is_set():
        time.sleep(15)
        with db.tx(readonly=True) as t:
            cancellation = t.fetchone("SELECT cancel_requested_at FROM execution_jobs WHERE id = $1", job["id"])
        if cancellation and cancellation["cancel_requested_at"]:
            try:
                adapter.cancel(creds, sub.provider_job_id)
            except Exception:  # noqa: BLE001 - cancellation is still recorded locally
                log.warning("provider cancellation failed for job %s", job["id"], exc_info=True)
            finish(db, settings, job, "cancelled", None, "cancelled",
                   "Cancelled by user; cancellation was sent to the provider.", None, {})
            return
        try:
            st = adapter.status(creds, sub.provider_job_id)
        except ProviderError as e:
            if e.retryable:
                continue
            finish(db, settings, job, "failed", None, e.code, str(e), None, {})
            return
        with db.tx() as t:
            t.execute("UPDATE execution_jobs SET status = $2, raw_status = $3, heartbeat_at = now() WHERE id = $1",
                      job["id"], st.status if st.status != "collecting" else "collecting", st.raw_status)
            _event(t, job, "provider_status", st.status, None, st.raw_status)
        if st.status in ("failed", "cancelled"):
            finish(db, settings, job, st.status, None, "provider_" + st.status, f"Provider reported {st.raw_status}", None, {})
            return
        if st.status == "collecting":
            finish(db, settings, job, "failed", None, "results_not_implemented",
                   "The provider reports completion, but result retrieval for this adapter is not implemented yet. "
                   f"Retrieve results in the provider console (job {sub.provider_job_id}).", None, {})
            return
    if STOP.is_set():
        finish(db, settings, job, "failed", None, "worker_stopped",
               "The worker stopped while the provider job was being monitored. Check the provider console before rerunning.", None, {})
    else:
        with db.tx() as t:
            t.execute("UPDATE execution_jobs SET status = 'unknown', finished_at = now() WHERE id = $1", job["id"])
            _event(t, job, "unknown", "unknown", "Status polling ended before the provider reported a final state")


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
    log.info("worker %s started", WORKER_ID)
    last_recover = 0.0
    while not STOP.is_set():
        try:
            hb.write_text(str(time.time()))
            if time.time() - last_recover > 60:
                recover_stale(db)
                last_recover = time.time()
            job = claim(db)
            if not job:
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
