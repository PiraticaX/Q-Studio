"""Execution jobs, experiments, results, logs and live status (Server-Sent Events)."""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import uuid
from typing import Literal

from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response, StreamingResponse

from qstudio_quantum.algorithms import LIBRARY
from qstudio_quantum.esol import ALGORITHM_ID as ESOL_ID, DATA_FILES as ESOL_FILES, DIGESTS as ESOL_HASHES
from qstudio_quantum.parsers import parse_source
from qstudio_quantum.portfolio import ALGORITHM_ID as NIKKEI225_ID, DATA_SHA256
from qstudio_quantum.qsir import Circuit, QSIRError, validate
from qstudio_quantum.structures import MAX_STRUCTURE_BYTES, parse_structure
from qstudio_quantum.simulator import MAX_DENSITY_QUBITS, MAX_STATEVECTOR_QUBITS, NoiseModel, SimulationError

from ..db import Json, Tx
from ..http import ApiError, Ctx, api, async_handler, forbidden, not_found
from ..services.access import require_project
from ..services.billing import check_job_quota
from ..services.costs import compute_estimate, evaluate_budgets, jsonable, save_estimate
from ..services.events import activity, audit
from ..crypto_agility import SignedManifest, configured_manifest_keys, verify_manifest

ACTIVE = ("draft", "validating", "queued", "provisioning", "compiling", "submitted", "running", "collecting")
TERMINAL = ("succeeded", "failed", "cancelled", "timed_out", "unknown")


class JobBody(BaseModel):
    kind: Literal["circuit", "source", "native", "algorithm"]
    circuit_id: str | None = None
    qsir: dict | None = None
    source_path: str | None = None
    source: str | None = Field(default=None, max_length=2_000_000)
    framework: Literal["qiskit", "cirq", "pennylane", "openqasm", "python"] | None = None
    algorithm_id: str | None = None
    algorithm_params: dict = Field(default_factory=dict)
    structure_paths: list[str] = Field(default_factory=list, max_length=8)
    portfolio_data_path: str | None = Field(default=None, max_length=512)
    provider_id: str = "qstudio_local"
    backend: str = "statevector"
    credential_id: str | None = None
    shots: int = Field(default=1024, ge=0, le=1_000_000)
    seed: int | None = Field(default=None, ge=0, le=2**31 - 1)
    noise: dict | None = None
    parameter_bindings: dict[str, float] = Field(default_factory=dict)
    allow_partial: bool = False
    experiment_id: str | None = None
    experiment_name: str | None = Field(default=None, max_length=200)
    idempotency_key: str | None = Field(default=None, max_length=100)
    confirm_hardware: bool = False
    timeout_seconds: int | None = Field(default=None, ge=1, le=3600)
    estimated_seconds: float | None = Field(default=None, ge=0, le=86400)


class ExperimentBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10000)
    tags: list[str] = Field(default_factory=list)
    parent_experiment_id: str | None = None


def _event(t: Tx, job: dict, event_type: str, status: str | None = None, message: str | None = None) -> None:
    t.execute("""INSERT INTO job_events (job_id, workspace_id, event_type, status, message) VALUES ($1,$2,$3,$4,$5)""",
              job["id"], job["workspace_id"], event_type, status, message)


def _resolve_circuit(t: Tx, ctx: Ctx, p: dict, b: JobBody) -> tuple[dict | None, dict | None, str | None, str | None]:
    """Return (circuit qsir, conversion info, source text, source path)."""
    if b.kind == "circuit":
        if b.circuit_id:
            row = t.fetchone("SELECT qsir FROM circuits WHERE id = $1::uuid AND project_id = $2 AND deleted_at IS NULL",
                             b.circuit_id, p["id"])
            if not row:
                raise not_found("Circuit")
            return row["qsir"], None, None, None
        if b.qsir:
            return b.qsir, None, None, None
        raise ApiError(422, "missing_circuit", "Provide circuit_id or qsir")
    if b.kind in ("source", "native"):
        src, path = b.source, b.source_path
        if path:
            from .projects import clean_path, file_bytes
            row = t.fetchone("SELECT * FROM project_files WHERE project_id = $1 AND path = $2 AND deleted_at IS NULL",
                             p["id"], clean_path(path))
            if not row:
                raise not_found("Source file")
            src = file_bytes(row).decode()
        if not src:
            raise ApiError(422, "missing_source", "Provide source_path or source")
        if b.kind == "native":
            return None, None, src, path
        fw = b.framework if b.framework != "python" else None
        res = parse_source(src, fw)
        conv = {k: v for k, v in res.to_dict().items() if k != "circuit"}
        if res.circuit is None:
            raise ApiError(422, "conversion_failed", "No circuit could be extracted statically from this source. "
                           "Use 'Run natively' for arbitrary Python, or fix the reported lines.", conv)
        if res.fidelity in ("partial", "unsupported") and not b.allow_partial:
            raise ApiError(422, "partial_conversion", "Some constructs could not be represented; the extracted "
                           "circuit would not match your program. Fix them, run natively, or allow partial execution.", conv)
        return res.circuit.to_dict(), conv, src, path
    if b.kind == "algorithm":
        a = LIBRARY.get(b.algorithm_id or "")
        if not a:
            raise not_found("Algorithm")
        try:
            c = a.build(b.algorithm_params)
        except (ValueError, KeyError) as e:
            raise ApiError(422, "invalid_parameters", str(e))
        return c.to_dict(), None, None, None
    raise ApiError(422, "invalid_kind", "Unknown job kind")


@api("POST", "/api/v1/projects/{project_id}/jobs", body=JobBody, scope="jobs")
def submit_job(ctx: Ctx):
    return _submit_job(ctx)


def _submit_job(ctx: Ctx, *, use_saved_esol_inputs: bool = False, saved_structures: list | None = None):
    b: JobBody = ctx.body
    hardware = b.provider_id != "qstudio_local"
    if b.kind == "algorithm" and b.algorithm_id == ESOL_ID:
        if hardware or b.backend != "statevector" or b.noise or b.parameter_bindings:
            raise ApiError(422, "invalid_esol_run", "Use the ideal Statevector simulator for ESOL")
    if b.portfolio_data_path is not None and (b.kind != "algorithm" or b.algorithm_id != NIKKEI225_ID):
        raise ApiError(422, "invalid_parameters", "Portfolio data files require the Nikkei 225 algorithm")
    if b.kind == "algorithm" and b.algorithm_id == NIKKEI225_ID:
        if hardware or b.backend != "statevector" or b.noise or b.shots < 1 or b.parameter_bindings:
            raise ApiError(422, "invalid_portfolio_run", "Use the ideal Statevector simulator with at least one shot")
    if ctx.settings.env == "desktop" and (hardware or b.kind == "native"):
        raise ApiError(422, "desktop_simulation_only",
                       "Desktop runs validated circuits on the bundled simulators. Native Python and hardware jobs are unavailable.")
    if b.backend not in ("statevector", "density_matrix") and not hardware:
        raise ApiError(422, "invalid_backend", "Local backends: statevector, density_matrix")
    try:
        nm = NoiseModel.from_dict(b.noise)
    except (SimulationError, TypeError) as e:
        raise ApiError(422, "invalid_noise", str(e))
    if nm and nm.gate_noise() and b.backend != "density_matrix":
        raise ApiError(422, "invalid_backend", "Gate noise requires the density-matrix simulator")
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "job.run", allow_archived=False)
        if hardware:
            if "job.hardware" not in p["my_permissions"]:
                raise forbidden("Your role cannot submit hardware jobs")
            if not b.confirm_hardware:
                raise ApiError(409, "confirmation_required", "External hardware submissions may incur provider charges. "
                               "Review the preflight report and confirm explicitly.")
            if not b.credential_id:
                raise ApiError(422, "credential_required", "Select a provider connection for this job")
            cred = t.fetchone("SELECT id, provider_id, status FROM provider_credentials WHERE id = $1::uuid AND revoked_at IS NULL",
                              b.credential_id)
            if not cred or cred["provider_id"] != b.provider_id:
                raise not_found("Provider connection")
        if b.idempotency_key:
            prev = t.fetchone("SELECT id, status FROM execution_jobs WHERE submitted_by = $1 AND idempotency_key = $2",
                              ctx.user_id, b.idempotency_key)
            if prev:
                return {"job": prev, "idempotent_replay": True}
        if b.portfolio_data_path is not None:
            from .projects import clean_path, file_bytes
            from qstudio_quantum.portfolio import MAX_DATA_BYTES

            path = clean_path(b.portfolio_data_path)
            row = t.fetchone("""SELECT * FROM project_files
                                WHERE project_id = $1 AND path = $2 AND deleted_at IS NULL""", p["id"], path)
            if not row:
                raise not_found("Portfolio data file")
            if row["size_bytes"] > MAX_DATA_BYTES:
                raise ApiError(422, "invalid_parameters", "Benchmark file must be at most 500 KB")
            try:
                benchmark = file_bytes(row).decode("ascii")
            except UnicodeDecodeError as e:
                raise ApiError(422, "invalid_parameters", "Choose the original OR-Library port5.txt file") from e
            # The job keeps a snapshot. Reruns remain reproducible after project file edits.
            b.algorithm_params = {"benchmark": benchmark, "benchmark_path": path}
        if b.kind == "algorithm" and b.algorithm_id == ESOL_ID and not use_saved_esol_inputs:
            from .projects import file_bytes

            snapshot = {}
            for key, path in ESOL_FILES.items():
                row = t.fetchone("""SELECT * FROM project_files
                                    WHERE project_id = $1 AND path = $2 AND deleted_at IS NULL""", p["id"], path)
                if not row:
                    raise not_found(f"ESOL project file {path}")
                if row["size_bytes"] > 500_000:
                    raise ApiError(422, "invalid_parameters", f"{path} is larger than 500 KB")
                try:
                    snapshot[key] = file_bytes(row).decode("utf-8")
                except UnicodeDecodeError as e:
                    raise ApiError(422, "invalid_parameters", f"{path} must be UTF-8") from e
            b.algorithm_params = snapshot
        structures = saved_structures if saved_structures is not None else []
        if b.structure_paths:
            from .projects import clean_path, file_bytes

            for path in dict.fromkeys(map(clean_path, b.structure_paths)):
                row = t.fetchone("""SELECT * FROM project_files
                                    WHERE project_id = $1 AND path = $2 AND deleted_at IS NULL""", p["id"], path)
                if not row:
                    raise not_found("Molecular structure file")
                if row["size_bytes"] > MAX_STRUCTURE_BYTES:
                    raise ApiError(422, "invalid_structure", "A structure file must be at most 64 KB")
                try:
                    structures.append(parse_structure(path, file_bytes(row)))
                except ValueError as exc:
                    raise ApiError(422, "invalid_structure", str(exc)) from exc
        qsir, conversion, source, source_path = _resolve_circuit(t, ctx, p, b)
        num_qubits, circuit_hash = 0, None
        if qsir is not None:
            try:
                c = Circuit.from_dict(qsir)
                c.parameters = {**c.parameters, **b.parameter_bindings}
                validate(c)
            except QSIRError as e:
                raise ApiError(422, "invalid_circuit", str(e), {"op_id": e.op_id})
            num_qubits = c.num_qubits
            circuit_hash = c.content_hash()
            limit = MAX_DENSITY_QUBITS if b.backend == "density_matrix" else MAX_STATEVECTOR_QUBITS
            if not hardware and num_qubits > limit:
                raise ApiError(422, "too_many_qubits", f"{b.backend} simulation is limited to {limit} qubits "
                               f"(memory grows as {'4' if b.backend == 'density_matrix' else '2'}^n)")
        ws = t.fetchone("SELECT organisation_id FROM workspaces WHERE id = $1", p["workspace_id"])
        quota = check_job_quota(t, ws["organisation_id"], num_qubits, b.shots, b.backend, hardware)
        estimate, budget = None, None
        if hardware:
            estimate, budget = _hardware_preflight(t, p, b, qsir)
        exp_id = b.experiment_id
        if exp_id:
            if not t.fetchval("SELECT 1 FROM experiments WHERE id = $1::uuid AND project_id = $2", exp_id, p["id"]):
                raise not_found("Experiment")
        else:
            label = b.experiment_name or (f"{b.kind.title()} run · {source_path or b.algorithm_id or 'circuit'}")
            exp_id = t.fetchval("""INSERT INTO experiments (project_id, workspace_id, name, created_by) VALUES ($1,$2,$3,$4)
                                   RETURNING id""", p["id"], p["workspace_id"], label[:200], ctx.user_id)
        spec = {"kind": b.kind, "circuit": qsir, "source": source, "source_path": source_path,
                "framework": b.framework or (conversion or {}).get("framework"), "conversion": conversion,
                "algorithm_id": b.algorithm_id, "algorithm_params": b.algorithm_params, "shots": b.shots, "seed": b.seed,
                "noise": b.noise, "parameter_bindings": b.parameter_bindings, "method": b.backend,
                "credential_id": b.credential_id, "allow_partial": b.allow_partial, "structures": structures}
        rejected = budget is not None and not budget["allowed"]
        job = t.fetchone("""INSERT INTO execution_jobs (experiment_id, project_id, workspace_id, organisation_id, submitted_by, kind,
                              mode, provider_id, backend, framework, status, idempotency_key, spec, source_file_path, source_hash,
                              circuit_hash, shots, seed, timeout_seconds)
                            VALUES ($1::uuid,$2,$3,$4,$5,$6,$7,$8,$9,$10,$19,$11,$12,$13,$14,$15,$16,$17,$18) RETURNING *""",
                         exp_id, p["id"], p["workspace_id"], ws["organisation_id"], ctx.user_id, b.kind,
                         "provider" if hardware else "managed", b.provider_id, b.backend, spec["framework"],
                         b.idempotency_key, Json(spec), source_path,
                         "sha256:" + hashlib.sha256(source.encode()).hexdigest() if source else None,
                         circuit_hash, b.shots, b.seed, min(b.timeout_seconds or quota["timeout_seconds"], quota["timeout_seconds"]),
                         "failed" if rejected else "queued")
        if hardware:
            _event(t, job, "backend_selected", job["status"], f"{b.provider_id} backend {b.backend}, {b.shots} shots")
            save_estimate(t, estimate, p["workspace_id"], p["id"], job["id"], ctx.user_id)
            _event(t, job, "estimate_created", job["status"], _estimate_line(estimate))
        if rejected:
            first = budget["blocking"][0]["problem"]
            job = t.fetchone("""UPDATE execution_jobs SET error_code = $2, error_message = $3, finished_at = now()
                                WHERE id = $1 RETURNING *""", job["id"], first["code"], first["message"])
            _event(t, job, "budget_rejected", "failed", first["message"])
            audit(t, ctx, "job.budget_rejected", target_type="job", target_id=job["id"], workspace_id=p["workspace_id"],
                  outcome="denied", details={"provider": b.provider_id, "backend": b.backend, "shots": b.shots,
                                             "estimate": jsonable(estimate), "blocking": budget["blocking"]})
        else:
            if budget and budget["budgets"]:
                _event(t, job, "budget_checked", "queued",
                       "Within budget" + (f" ({len(budget['warnings'])} soft-limit warning(s))" if budget["warnings"] else ""))
            _event(t, job, "submitted", "queued", f"Queued for {b.provider_id}/{b.backend}")
            t.execute("""INSERT INTO usage_records (organisation_id, workspace_id, user_id, meter, quantity, job_id)
                         VALUES ($1,$2,$3,'jobs',1,$4)""", ws["organisation_id"], p["workspace_id"], ctx.user_id, job["id"])
            activity(t, p, ctx.user_id, "job.submitted", {"job_id": str(job["id"]), "kind": b.kind, "backend": b.backend})
            audit(t, ctx, "job.submitted", target_type="job", target_id=job["id"], workspace_id=p["workspace_id"],
                  details={"provider": b.provider_id, "backend": b.backend, "shots": b.shots, "hardware": hardware,
                           **({"estimate": jsonable(estimate)} if estimate else {})})
    if rejected:
        first = budget["blocking"][0]["problem"]
        raise ApiError(402, first["code"], first["message"], {"job_id": str(job["id"]), "estimate": jsonable(estimate),
                                                               "budgets": budget["budgets"]})
    out = {"job": _job_out(job), "conversion": conversion}
    if hardware:
        out["estimate"] = jsonable(estimate)
        out["budget"] = budget
    return out


def _estimate_line(est: dict) -> str:
    if est["amount"] is None:
        return "No cost estimate available: " + est["details"].get("reason", "")
    src = "provider-reported" if est["basis"] == "provider_reported" else "rate card"
    return f"Estimated {est['amount']} {est['currency']} ({src}; your provider bills you directly)"


def _hardware_preflight(t: Tx, p: dict, b: JobBody, qsir: dict | None) -> tuple[dict, dict]:
    """Capability checks, cost estimate and budget evaluation (budget rows locked) for a hardware job."""
    from qstudio_quantum.providers import ProviderError, get_adapter
    try:
        adapter = get_adapter(b.provider_id)
    except ProviderError as e:
        raise ApiError(422, "unsupported_provider", str(e))
    caps = adapter.info.capabilities
    if not adapter.info.hardware or not caps.result_retrieval:
        raise ApiError(422, "unsupported_provider", f"{adapter.info.name} cannot run hardware jobs in this build")
    if qsir is None:
        raise ApiError(422, "hardware_requires_circuit", "Hardware providers run circuits, not arbitrary Python. "
                       "Submit a circuit, an algorithm, or a statically convertible source file.")
    c = Circuit.from_dict(qsir)
    if not any(op.gate == "measure" for op in c.operations):
        raise ApiError(422, "no_measurements", "Hardware returns measurement outcomes only; add measurements to the circuit.")
    if b.shots <= 0:
        raise ApiError(422, "invalid_shots", "Hardware execution needs at least one shot")
    if b.noise:
        raise ApiError(422, "invalid_noise", "Synthetic noise models apply to the local simulator only")
    from qstudio_quantum.qsir import is_dynamic
    if is_dynamic(c) and caps.mid_circuit_measurement is not True:
        raise ApiError(422, "unsupported_program", f"{adapter.info.name}: dynamic circuits (mid-circuit measurement, "
                       "reset or feed-forward) are not supported by this adapter yet.")
    if caps.max_shots and b.shots > caps.max_shots:
        raise ApiError(422, "invalid_shots", f"{adapter.info.name} accepts at most {caps.max_shots} shots")
    est = compute_estimate(t, p["workspace_id"], b.provider_id, b.backend, b.shots,
                           estimated_seconds=b.estimated_seconds)
    budget = evaluate_budgets(t, p["workspace_id"], p["id"], est, lock=True)
    return est, budget


def _job_out(j: dict) -> dict:
    out = {k: v for k, v in j.items() if k != "spec"}
    out["hardware"] = j.get("mode") == "provider"
    spec = j.get("spec") or {}
    out["config"] = {k: spec.get(k) for k in ("shots", "seed", "noise", "parameter_bindings", "method", "algorithm_id",
                                              "algorithm_params", "source_path", "framework")}
    if spec.get("algorithm_id") == NIKKEI225_ID:
        out["config"]["algorithm_params"] = {"data_sha256": DATA_SHA256}
        if path := (spec.get("algorithm_params") or {}).get("benchmark_path"):
            out["config"]["algorithm_params"]["benchmark_path"] = path
    if spec.get("algorithm_id") == ESOL_ID:
        out["config"]["algorithm_params"] = {"dataset_hashes": ESOL_HASHES}
    if spec.get("structures"):
        out["structures"] = spec["structures"]
    out["conversion"] = spec.get("conversion")
    return out


def _load_job(t: Tx, ctx: Ctx, perm: str = "project.read") -> tuple[dict, dict]:
    j = t.fetchone("SELECT * FROM execution_jobs WHERE id = $1", ctx.uuid_param("job_id"))
    if not j:
        raise not_found("Job")
    p = require_project(t, ctx.user_id, j["project_id"], perm)
    return j, p


@api("GET", "/api/v1/projects/{project_id}/jobs")
def list_jobs(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        rows = t.fetch("""SELECT j.*, e.name AS experiment_name, u.display_name AS submitted_by_name,
                                 r.summary AS result_summary
                          FROM execution_jobs j LEFT JOIN experiments e ON e.id = j.experiment_id
                          JOIN users u ON u.id = j.submitted_by LEFT JOIN execution_results r ON r.job_id = j.id
                          WHERE j.project_id = $1 ORDER BY j.created_at DESC LIMIT $2""", p["id"], ctx.q_int("limit", 50, hi=500))
    return {"jobs": [_job_out(r) for r in rows]}


@api("GET", "/api/v1/jobs/{job_id}")
def get_job(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        j, p = _load_job(t, ctx)
        events = t.fetch("SELECT ts, event_type, status, raw_status, message FROM job_events WHERE job_id = $1 ORDER BY id", j["id"])
        res = t.fetchone("SELECT summary, payload_hash, size_bytes, created_at FROM execution_results WHERE job_id = $1", j["id"])
        exp = t.fetchone("SELECT id, name FROM experiments WHERE id = $1", j["experiment_id"]) if j["experiment_id"] else None
        attempts = t.fetch("""SELECT attempt, trigger_kind, outcome, raw_status, error_code, error_message, started_at, finished_at
                              FROM result_collection_attempts WHERE job_id = $1 ORDER BY attempt""", j["id"])
        est = t.fetchone("""SELECT basis, amount, currency, details, created_at FROM cost_estimates WHERE job_id = $1""", j["id"])
    out = _job_out(j)
    out.update(events=events, result=res, experiment=exp, project={"id": p["id"], "name": p["name"]},
               collection_attempts=attempts, estimate=est,
               can_retry_collection=_can_retry_collection(j) and "job.hardware" in p["my_permissions"])
    return {"job": out}


def _can_retry_collection(j: dict) -> bool:
    return (j.get("mode") == "provider" and j["status"] == "unknown" and j.get("result_state") == "retrieval_failed"
            and bool(j.get("provider_job_id")))


@api("POST", "/api/v1/jobs/{job_id}/collect", scope="jobs")
def retry_collection(ctx: Ctx):
    """Retry result retrieval for a provider job whose results could not be collected.

    This only re-reads results from the provider: it never re-submits the circuit, so it cannot
    create new provider charges. Concurrent requests are serialised: exactly one succeeds.
    """
    with ctx.tx() as t:
        j, p = _load_job(t, ctx, "job.run")
        if "job.hardware" not in p["my_permissions"]:
            raise forbidden("Your role cannot manage hardware jobs")
        if not _can_retry_collection(j):
            raise ApiError(409, "collection_not_retryable",
                           "Result retrieval can only be retried for hardware jobs whose results could not be retrieved")
        row = t.fetchone("""UPDATE execution_jobs SET status = 'collecting', result_state = 'pending', finished_at = NULL,
                              error_code = NULL, error_message = NULL, next_poll_at = now(),
                              provider_metadata = provider_metadata || jsonb_build_object('collection_request',
                                jsonb_build_object('pending', true, 'user_id', $2::text, 'requested_at', now()))
                            WHERE id = $1 AND status = 'unknown' AND result_state = 'retrieval_failed' RETURNING *""",
                         j["id"], str(ctx.user_id))
        if not row:
            raise ApiError(409, "collection_in_progress", "Result retrieval is already in progress")
        _event(t, j, "collection_retry_requested", "collecting", "Result retrieval retry requested (no resubmission)",
               )
        audit(t, ctx, "job.collection_retry", target_type="job", target_id=j["id"], workspace_id=p["workspace_id"],
              details={"provider_job_id": j["provider_job_id"]})
    return {"ok": True, "job": _job_out(row)}


def load_result(t: Tx, job_id: uuid.UUID) -> dict | None:
    from ..app_state import object_store
    r = t.fetchone("SELECT * FROM execution_results WHERE job_id = $1", job_id)
    if not r:
        return None
    if r["payload"] is not None:
        return r["payload"]
    return json.loads(object_store().get(r["storage_key"]))


@api("GET", "/api/v1/jobs/{job_id}/result")
def job_result(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        j, _ = _load_job(t, ctx)
        payload = load_result(t, j["id"])
    if payload is None:
        raise ApiError(404, "no_result", "This job has no result yet" if j["status"] in ACTIVE else "This job produced no result")
    return {"job_id": j["id"], "status": j["status"], "result": payload}


@api("GET", "/api/v1/jobs/{job_id}/manifest")
def job_manifest(ctx: Ctx):
    """Return the tamper-evident execution manifest without exposing key material."""
    with ctx.tx(readonly=True) as t:
        j, _ = _load_job(t, ctx)
        row = t.fetchone("""SELECT schema_version, crypto_policy_version, manifest, manifest_hash,
                                 signature_algorithm, key_id, signature, verification_status, created_at
                          FROM execution_manifests WHERE job_id = $1""", j["id"])
    if not row:
        raise ApiError(404, "no_manifest", "This job has no execution manifest yet")

    stored = SignedManifest(
        manifest=row["manifest"], manifest_hash=row["manifest_hash"],
        signature_algorithm=row["signature_algorithm"], key_id=row["key_id"],
        signature=row["signature"], verification=row["verification_status"],
    )
    try:
        _, public_key, _ = configured_manifest_keys()
        verified = verify_manifest(stored, public_key)
    except Exception:  # malformed deployment key material must not break job reads
        verified = False
    out = dict(row)
    out["verification_status"] = "verified" if verified else row["verification_status"]
    return {"job_id": j["id"], "manifest": out}


@api("GET", "/api/v1/jobs/{job_id}/logs")
def job_logs(ctx: Ctx):
    after = int(ctx.query.get("after", "0") or 0)
    with ctx.tx(readonly=True) as t:
        j, _ = _load_job(t, ctx)
        rows = t.fetch("SELECT id, ts, stream, line FROM execution_logs WHERE job_id = $1 AND id > $2 ORDER BY id LIMIT 2000", j["id"], after)
    return {"logs": rows}


@api("POST", "/api/v1/jobs/{job_id}/cancel", scope="jobs")
def cancel_job(ctx: Ctx):
    with ctx.tx() as t:
        j, p = _load_job(t, ctx, "job.run")
        if j["status"] in TERMINAL:
            raise ApiError(409, "job_finished", f"Job already {j['status']}")
        if j["status"] == "queued":
            t.execute("UPDATE execution_jobs SET status = 'cancelled', cancel_requested_at = now(), finished_at = now() WHERE id = $1", j["id"])
            _event(t, j, "cancelled", "cancelled", "Cancelled before execution started")
        else:
            t.execute("""UPDATE execution_jobs SET cancel_requested_at = now(),
                         next_poll_at = CASE WHEN mode = 'provider' AND provider_job_id IS NOT NULL THEN now() ELSE next_poll_at END
                         WHERE id = $1""", j["id"])
            _event(t, j, "cancel_requested", j["status"],
                   "Cancellation requested; it will be sent to the provider" if j["mode"] == "provider" and j["provider_job_id"]
                   else "Cancellation requested; the worker will stop the sandbox")
        audit(t, ctx, "job.cancel_requested", target_type="job", target_id=j["id"], workspace_id=p["workspace_id"])
    return {"ok": True}


class RerunBody(BaseModel):
    confirm_hardware: bool = False


@api("POST", "/api/v1/jobs/{job_id}/rerun", body=RerunBody, scope="jobs")
def rerun_job(ctx: Ctx):
    """Re-run a job as a new job. Hardware re-runs need fresh explicit confirmation (never automatic)."""
    confirm = bool(ctx.body and ctx.body.confirm_hardware)
    with ctx.tx(readonly=True) as t:
        j, p = _load_job(t, ctx, "job.run")
    spec = j["spec"]
    body = {"kind": spec["kind"], "qsir": spec.get("circuit") if spec["kind"] in ("circuit", "algorithm") else None,
            "source": spec.get("source"), "framework": spec.get("framework") if spec.get("framework") in
            ("qiskit", "cirq", "pennylane", "openqasm", "python") else None, "algorithm_id": spec.get("algorithm_id"),
            "algorithm_params": spec.get("algorithm_params") or {}, "provider_id": j["provider_id"], "backend": j["backend"],
            "shots": j["shots"], "seed": j["seed"], "noise": spec.get("noise"),
            "parameter_bindings": spec.get("parameter_bindings") or {}, "allow_partial": spec.get("allow_partial", False),
            "experiment_id": str(j["experiment_id"]) if j["experiment_id"] else None, "credential_id": spec.get("credential_id"),
            "confirm_hardware": confirm}
    if body["kind"] == "algorithm":
        body["kind"] = "algorithm"
    ctx.body = JobBody.model_validate({k: v for k, v in body.items() if v is not None})
    ctx.params["project_id"] = str(p["id"])
    out = _submit_job(ctx, use_saved_esol_inputs=spec.get("algorithm_id") == ESOL_ID,
                      saved_structures=spec.get("structures") or [])
    with ctx.tx() as t:
        t.execute("UPDATE execution_jobs SET parent_job_id = $2 WHERE id = $1", out["job"]["id"], j["id"])
    out["job"]["parent_job_id"] = j["id"]
    return out


@api("GET", "/api/v1/jobs/{job_id}/events")
@async_handler
async def job_events_stream(ctx: Ctx):
    """SSE stream: emits `status`, `log` and `done` events until the job is terminal."""
    def snapshot(after_log: int, after_evt: int):
        with ctx.tx(readonly=True) as t:
            j, _ = _load_job(t, ctx)
            logs = t.fetch("SELECT id, stream, line FROM execution_logs WHERE job_id = $1 AND id > $2 ORDER BY id LIMIT 500", j["id"], after_log)
            evts = t.fetch("SELECT id, ts, event_type, status, message FROM job_events WHERE job_id = $1 AND id > $2 ORDER BY id", j["id"], after_evt)
            return j, logs, evts

    j0, _, _ = await run_in_threadpool(snapshot, 0, 0)

    async def gen():
        last_log, last_evt, last_status = 0, 0, None
        for _ in range(3600):  # hard cap ~30 min at 0.5 s
            j, logs, evts = await run_in_threadpool(snapshot, last_log, last_evt)
            for e in evts:
                last_evt = e["id"]
                yield f"event: job_event\ndata: {json.dumps(e, default=str)}\n\n"
            for ln in logs:
                last_log = ln["id"]
                yield f"event: log\ndata: {json.dumps(ln, default=str)}\n\n"
            if j["status"] != last_status:
                last_status = j["status"]
                yield f"event: status\ndata: {json.dumps({'status': j['status'], 'runtime_ms': j['runtime_ms']})}\n\n"
            if j["status"] in TERMINAL:
                yield f"event: done\ndata: {json.dumps({'status': j['status']})}\n\n"
                return
            yield ": keepalive\n\n"
            await asyncio.sleep(0.5)

    _ = j0
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@api("GET", "/api/v1/jobs/{job_id}/export")
def export_job(ctx: Ctx):
    fmt = ctx.query.get("format", "json")
    with ctx.tx() as t:
        j, p = _load_job(t, ctx)
        if "export" not in p["my_permissions"]:
            raise forbidden("Your role does not allow exports")
        payload = load_result(t, j["id"])
        logs = t.fetch("SELECT ts, stream, line FROM execution_logs WHERE job_id = $1 ORDER BY id", j["id"])
        exp = t.fetchone("SELECT * FROM experiments WHERE id = $1", j["experiment_id"]) if j["experiment_id"] else None
        audit(t, ctx, "export.job", target_type="job", target_id=j["id"], workspace_id=p["workspace_id"], details={"format": fmt})
    name = f"qstudio-job-{str(j['id'])[:8]}"
    if fmt == "logs":
        text = "\n".join(f"{l['ts'].isoformat()} [{l['stream']}] {l['line']}" for l in logs) + "\n"
        return Response(text, media_type="text/plain; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{name}.log"'})
    if payload is None:
        raise ApiError(404, "no_result", "This job has no result to export")
    r = payload.get("result") or {}
    if fmt == "json":
        doc = {"job": _job_out(j), "experiment": exp, "result": payload,
               "provenance": {"exported_by": str(ctx.user_id), "theme_version": "1.0.0",
                              "note": "Counts are sampled statistics; state data is simulator-only."}}
        return Response(json.dumps(doc, default=str, indent=2), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{name}.json"'})
    if fmt == "csv":
        if not r.get("counts"):
            raise ApiError(404, "no_counts", "This result has no measurement counts")
        buf = io.StringIO()
        w = csv.writer(buf)
        total = sum(r["counts"].values())
        w.writerow(["bitstring", "count", "frequency", "exact_probability"])
        for k, v in sorted(r["counts"].items()):
            w.writerow([k, v, v / total, (r.get("probabilities") or {}).get(k, "")])
        buf.write(f"# shots={total}; seed={r.get('seed')}; bit order: classical bit 0 is the right-most character\n")
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}-counts.csv"'})
    if fmt == "statevector_csv":
        if not r.get("statevector"):
            raise ApiError(404, "no_state", "No statevector is available for this job")
        n = r["num_qubits"]
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["index", "basis", "re", "im", "probability"])
        for i, (re_, im) in enumerate(r["statevector"]):
            w.writerow([i, format(i, f"0{n}b"), re_, im, re_ * re_ + im * im])
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}-statevector.csv"'})
    if fmt == "pdf":
        from ..services.render import report_pdf
        data = report_pdf(j, payload, p, exp, logs)
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}-report.pdf"'})
    raise ApiError(400, "invalid_format", "format must be json, csv, statevector_csv, logs or pdf")


# ---------------------------------------------------------------- experiments
@api("GET", "/api/v1/projects/{project_id}/experiments")
def list_experiments(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        rows = t.fetch("""SELECT e.*, u.display_name AS author,
                                 (SELECT count(*) FROM execution_jobs j WHERE j.experiment_id = e.id) AS job_count,
                                 COALESCE(
                                   (SELECT j.status FROM execution_jobs j WHERE j.experiment_id = e.id
                                    AND j.status IN ('draft','validating','queued','provisioning','compiling','submitted','running','collecting')
                                    ORDER BY j.created_at DESC LIMIT 1),
                                   (SELECT CASE
                                     WHEN bool_or(j.status = 'failed') THEN 'failed'
                                     WHEN bool_or(j.status = 'timed_out') THEN 'timed_out'
                                     WHEN bool_or(j.status = 'unknown') THEN 'unknown'
                                     WHEN bool_or(j.status = 'succeeded') THEN 'succeeded'
                                     WHEN bool_or(j.status = 'cancelled') THEN 'cancelled'
                                   END FROM execution_jobs j WHERE j.experiment_id = e.id)
                                 ) AS status,
                                 (SELECT max(j.created_at) FROM execution_jobs j WHERE j.experiment_id = e.id) AS last_run_at
                          FROM experiments e JOIN users u ON u.id = e.created_by WHERE e.project_id = $1
                          ORDER BY (SELECT max(j.created_at) FROM execution_jobs j WHERE j.experiment_id = e.id) DESC NULLS LAST,
                                   e.created_at DESC""", p["id"])
    return {"experiments": rows}


@api("POST", "/api/v1/projects/{project_id}/experiments", body=ExperimentBody)
def create_experiment(ctx: Ctx):
    b: ExperimentBody = ctx.body
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"), "project.edit")
        eid = t.fetchval("""INSERT INTO experiments (project_id, workspace_id, name, description, tags, parent_experiment_id, created_by)
                            VALUES ($1,$2,$3,$4,$5,$6::uuid,$7) RETURNING id""", p["id"], p["workspace_id"], b.name, b.description,
                         b.tags, b.parent_experiment_id, ctx.user_id)
        activity(t, p, ctx.user_id, "experiment.created", {"name": b.name})
    return {"id": eid}


@api("GET", "/api/v1/experiments/{experiment_id}")
def get_experiment(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        e = t.fetchone("SELECT * FROM experiments WHERE id = $1", ctx.uuid_param("experiment_id"))
        if not e:
            raise not_found("Experiment")
        require_project(t, ctx.user_id, e["project_id"])
        jobs = t.fetch("""SELECT j.*, r.summary AS result_summary FROM execution_jobs j LEFT JOIN execution_results r ON r.job_id = j.id
                          WHERE j.experiment_id = $1 ORDER BY j.created_at DESC""", e["id"])
    return {"experiment": e, "jobs": [_job_out(j) for j in jobs]}


class ExperimentPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10000)
    tags: list[str] | None = None


@api("PATCH", "/api/v1/experiments/{experiment_id}", body=ExperimentPatch)
def update_experiment(ctx: Ctx):
    with ctx.tx() as t:
        e = t.fetchone("SELECT * FROM experiments WHERE id = $1", ctx.uuid_param("experiment_id"))
        if not e:
            raise not_found("Experiment")
        require_project(t, ctx.user_id, e["project_id"], "project.edit")
        for k, v in ctx.body.model_dump(exclude_unset=True).items():
            t.execute(f"UPDATE experiments SET {k} = $2 WHERE id = $1", e["id"], v)
    return {"ok": True}


def _distance(a: dict[str, float], b: dict[str, float]) -> dict[str, float]:
    keys = set(a) | set(b)
    tvd = 0.5 * sum(abs(a.get(k, 0) - b.get(k, 0)) for k in keys)
    bc = sum((a.get(k, 0) * b.get(k, 0)) ** 0.5 for k in keys)
    bc = min(bc, 1.0)
    return {"total_variation_distance": tvd, "hellinger_fidelity": bc * bc, "hellinger_distance": max(0.0, 1 - bc) ** 0.5}


def _run_class(j: dict, r: dict) -> str:
    """Execution class used by the comparison report."""
    if j["mode"] == "provider":
        if r.get("mitigation"):
            return "hardware_mitigated"
        return "provider_simulator" if r.get("source") == "provider_simulator" else "hardware_raw"
    if (r.get("environment") or {}).get("device") == "gpu":
        return "gpu_simulation"
    noise = r.get("noise") or (j.get("spec") or {}).get("noise")
    return "noisy_simulation" if noise else "ideal_simulation"


RUN_CLASS_LABEL = {"ideal_simulation": "Local ideal simulation", "noisy_simulation": "Local noisy simulation (synthetic noise)",
                   "gpu_simulation": "GPU simulation", "provider_simulator": "Provider-managed simulator",
                   "hardware_raw": "Hardware (raw counts)", "hardware_mitigated": "Hardware (mitigated)"}


def job_for_user(t: Tx, user_id: uuid.UUID, job_id: str, perm: str = "project.read") -> tuple[dict, dict]:
    """Load a job the user may read (RLS + project role). Unknown/foreign ids are indistinguishable: 404."""
    try:
        jid = uuid.UUID(str(job_id))
    except ValueError:
        raise not_found("Job")
    j = t.fetchone("SELECT * FROM execution_jobs WHERE id = $1", jid)
    if not j:
        raise not_found("Job")
    p = require_project(t, user_id, j["project_id"], perm)
    return j, p


@api("GET", "/api/v1/compare")
def compare_jobs(ctx: Ctx):
    """Comparison report across local ideal, noisy, GPU, provider-simulator and hardware runs.

    Distances are only reported for valid pairs: same circuit (content hash), same classical
    register width, and a distribution on both sides. Everything else is reported as not
    comparable with the reason — never ranked.
    """
    ids = [x for x in (ctx.query.get("jobs") or "").split(",") if x][:6]
    if len(ids) < 2:
        raise ApiError(422, "need_two", "Select at least two jobs to compare")
    with ctx.tx(readonly=True) as t:
        return comparison_report(t, ctx.user_id, ids)


def comparison_report(t: Tx, user_id: uuid.UUID, ids: list[str]) -> dict:
    from qstudio_quantum.providers.contract import distribution
    out = []
    for jid in ids:
        j, _ = job_for_user(t, user_id, jid)
        payload = load_result(t, j["id"]) or {}
        r = payload.get("result") or {}
        dist, source = distribution(r) if r else (None, "none")
        width = len(next(iter(dist))) if dist else None
        cls = _run_class(j, {**r, "environment": payload.get("environment")})
        est = t.fetchone("SELECT basis, amount, currency FROM cost_estimates WHERE job_id = $1", j["id"])
        exp = t.fetchone("SELECT name FROM experiments WHERE id = $1", j["experiment_id"]) if j["experiment_id"] else None
        spec = j.get("spec") or {}
        out.append({"job_id": j["id"], "status": j["status"], "provider_id": j["provider_id"], "backend": j["backend"],
                    "shots": j["shots"], "shots_observed": r.get("shots_observed") or (sum(r["counts"].values()) if r.get("counts") else None),
                    "seed": r.get("seed"), "noise": r.get("noise"), "runtime_ms": j["runtime_ms"],
                    "metrics": r.get("metrics"), "distribution": dist or {}, "circuit_hash": j["circuit_hash"],
                    "source_hash": j["source_hash"], "parameter_bindings": spec.get("parameter_bindings") or {},
                    "created_at": j["created_at"], "experiment_name": exp["name"] if exp else None,
                    "conversion_fidelity": (spec.get("conversion") or {}).get("fidelity"),
                    "environment": {k: (j.get("environment") or {}).get(k) for k in ("engine", "engine_version", "python",
                                                                                     "numpy", "provider_id", "backend")
                                    if (j.get("environment") or {}).get(k) is not None},
                    "warnings": [w.get("message") for w in (r.get("warnings") or []) if isinstance(w, dict)][:10],
                    "distribution_source": source, "bit_width": width, "run_class": cls,
                    "run_class_label": RUN_CLASS_LABEL[cls], "result_state": j.get("result_state"),
                    "raw_status": j.get("raw_status"), "provider_job_id": j.get("provider_job_id"),
                    "estimate": est, "available": bool(dist)})
    pairs = []
    for i in range(len(out)):
        for k in range(i + 1, len(out)):
            a, b = out[i], out[k]
            reason = None
            if not a["available"] or not b["available"]:
                reason = "One of the runs has no stored result"
            elif a["circuit_hash"] is None or a["circuit_hash"] != b["circuit_hash"]:
                reason = "Different circuits: distances between different programs are not meaningful"
            elif a["bit_width"] != b["bit_width"]:
                reason = "Different classical register widths"
            pair = {"a": a["job_id"], "b": b["job_id"], "same_circuit": a["circuit_hash"] == b["circuit_hash"],
                    "valid": reason is None, "reason": reason, "a_class": a["run_class"], "b_class": b["run_class"]}
            if reason is None:
                pair.update(_distance(a["distribution"], b["distribution"]))
                n = [x["shots_observed"] for x in (a, b) if x["shots_observed"]]
                pair["sampling_note"] = (f"Empirical distributions from {' and '.join(str(x) for x in n)} shots include "
                                         "sampling error; small distances may not be significant.") if n else \
                    "Both sides are exact or provider-reported probabilities."
            else:
                pair.update(total_variation_distance=None, hellinger_fidelity=None, hellinger_distance=None)
            pairs.append(pair)
    classes = {c: [x["job_id"] for x in out if x["run_class"] == c] for c in RUN_CLASS_LABEL}
    missing = [RUN_CLASS_LABEL[c] for c, v in classes.items() if not v]
    return {"jobs": out, "pairs": pairs, "classes": classes,
            "not_included": missing,
            "methodology": "Distances are computed between empirical distributions (counts / observed shots), exact "
                           "simulator probabilities, or provider-reported probabilities. TVD = ½Σ|p−q|; Hellinger "
                           "fidelity = (Σ√(pq))²; Hellinger distance = √(1−Σ√(pq)). Pairs with different circuits or "
                           "register widths are flagged as not comparable and never ranked. Hardware results contain "
                           "no state data. Mitigated results (when present) are reported separately from raw counts."}
