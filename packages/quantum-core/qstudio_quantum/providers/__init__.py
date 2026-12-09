"""Provider adapter architecture.

Every provider exposes a machine-readable capability profile.  The
``support`` label follows the product specification (§2.3):

* ``native``       – implemented and tested in this repository
* ``adapter``      – implemented against the provider's documented API and
                     exercised with contract fixtures, but not yet verified
                     against a live account (credentials required)
* ``experimental`` – feature-flagged
* ``read_only``    – metadata/results only
* ``unsupported``  – no adapter in this build

"Unknown is not the same as supported": capabilities that have not been
verified are reported as ``None``.

Adapter contract (v1.1)
-----------------------
``validate_credentials``, ``list_backends``, ``describe_backend``,
``calibration``, ``submit``, ``status``, ``fetch_result``, ``cancel`` and
``provider_estimate``.  ``status`` never reports success: a provider
"completed" state maps to Q-Studio ``collecting`` and success is only reached
after ``fetch_result`` returns a validated ``qstudio.result/1`` document (see
``contract.py``).  Provider "queued" maps to Q-Studio ``submitted`` (the
Q-Studio ``queued`` status means "waiting for a Q-Studio worker").

Network access is isolated behind injectable transports (``http`` for IBM,
``session_factory`` for Braket) so automated tests run against recorded
contract fixtures and never call a live provider.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import statistics
import threading
import time
import zlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable

from ..generators import to_openqasm
from ..qsir import Circuit, is_dynamic
from ..simulator import MAX_DENSITY_QUBITS, MAX_STATEVECTOR_QUBITS, NoiseModel, RunOptions, run
from .contract import (BIT_ORDER, RESULT_SCHEMA, ResultContractError, hardware_result, measurement_map, now_iso,
                       redact_text, scrub)

__all__ = ["ADAPTERS", "AmazonBraketAdapter", "BIT_ORDER", "Capabilities", "IBMQuantumAdapter", "LocalSimulatorAdapter",
           "ProviderAdapter", "ProviderError", "ProviderInfo", "RESULT_SCHEMA", "ResultContractError", "SubmitResult",
           "get_adapter", "measurement_map", "provider_catalogue", "redact_text", "scrub"]


class ProviderError(RuntimeError):
    """A provider call failed.

    ``retryable`` means the *same read-only call* may be retried later (rate
    limit, transient 5xx).  It never authorises re-submitting a hardware job.
    """

    def __init__(self, message: str, code: str = "provider_error", retryable: bool = False,
                 http_status: int | None = None):
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.http_status = http_status


def http_error(status: int, action: str) -> ProviderError:
    """Map an HTTP status to a stable, secret-free ProviderError."""
    if status in (401, 403):
        return ProviderError(f"{action}: the provider rejected the credentials (HTTP {status})", "credentials_invalid",
                             False, status)
    if status == 404:
        return ProviderError(f"{action}: not found at the provider (HTTP 404)", "provider_not_found", False, status)
    if status == 409:
        return ProviderError(f"{action}: the provider reported a conflict or usage limit (HTTP 409)", "provider_conflict",
                             False, status)
    if status == 429:
        return ProviderError(f"{action}: rate limited by the provider (HTTP 429)", "rate_limited", True, status)
    if status >= 500:
        return ProviderError(f"{action}: provider unavailable (HTTP {status})", "provider_unavailable", True, status)
    return ProviderError(f"{action}: request rejected by the provider (HTTP {status})", "provider_rejected", False, status)


@dataclass
class Capabilities:
    program_types: list[str]
    max_qubits: int | None
    max_shots: int | None
    native_gates: list[str] | None
    mid_circuit_measurement: bool | None
    reset: bool | None
    classical_feed_forward: bool | None
    noise_models: bool | None
    cancellation: bool | None
    queue_metadata: bool | None
    cost_visibility: bool | None
    state_access: bool  # can return statevector / density matrix
    # v1.1
    result_retrieval: bool | None = None
    calibration_data: bool | None = None
    backend_discovery: bool | None = None
    cost_estimate_source: str = "none"   # "provider" | "rate_card" | "none"
    submission_idempotency: str = "none"  # "provider_token" | "single_submit_guard" | "none"
    hybrid_jobs: bool | None = None
    gpu: bool | None = None


@dataclass
class ProviderInfo:
    id: str
    name: str
    paradigm: str
    support: str
    route: str
    description: str
    credential_fields: list[dict[str, str]]
    capabilities: Capabilities
    status_note: str = ""
    docs_url: str = ""
    hardware: bool = False
    feature_flag: str | None = None
    verified_live: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = self.__dict__.copy()
        d["capabilities"] = self.capabilities.__dict__.copy()
        return d


@dataclass
class SubmitResult:
    provider_job_id: str
    raw_status: str
    status: str
    result: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class ProviderAdapter(ABC):
    info: ProviderInfo

    def secret_values(self, creds: dict[str, str]) -> list[str]:
        secret = {f["name"] for f in self.info.credential_fields if f.get("secret") == "true"}
        return [v for k, v in creds.items() if k in secret and v]

    @abstractmethod
    def validate_credentials(self, creds: dict[str, str]) -> dict[str, Any]: ...

    @abstractmethod
    def list_backends(self, creds: dict[str, str]) -> list[dict[str, Any]]: ...

    def describe_backend(self, creds: dict[str, str], backend: str) -> dict[str, Any]:
        raise ProviderError("Backend details are not available from this provider", "not_supported")

    def calibration(self, creds: dict[str, str], backend: str) -> dict[str, Any]:
        raise ProviderError("Calibration data is not available from this provider", "not_supported")

    @abstractmethod
    def submit(self, creds: dict[str, str], backend: str, circuit: Circuit, shots: int,
               options: dict[str, Any]) -> SubmitResult: ...

    def status(self, creds: dict[str, str], provider_job_id: str) -> SubmitResult:
        raise ProviderError("Status polling is not supported by this provider", "not_supported")

    def fetch_result(self, creds: dict[str, str], provider_job_id: str, context: dict[str, Any]) -> dict[str, Any]:
        raise ProviderError("Result retrieval is not implemented for this provider", "not_supported")

    def cancel(self, creds: dict[str, str], provider_job_id: str) -> bool:
        raise ProviderError("Cancellation is not supported by this provider", "not_supported")

    def provider_estimate(self, creds: dict[str, str], backend: str, shots: int) -> dict[str, Any] | None:
        """A cost estimate reported by the provider itself, or None. Never synthesised."""
        return None


def _median(values: list[float]) -> float | None:
    vals = [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return statistics.median(vals) if vals else None


# ----------------------------------------------------------------- local
class LocalSimulatorAdapter(ProviderAdapter):
    info = ProviderInfo(
        id="qstudio_local", name="Q-Studio native simulator", paradigm="gate-model (simulated)",
        support="native", route="In-process numerical simulation inside the isolated worker",
        description="Statevector and density-matrix simulation with synthetic noise channels and seeded sampling.",
        credential_fields=[],
        capabilities=Capabilities(
            program_types=["qsir", "openqasm2", "openqasm3", "qiskit (static subset)", "cirq (static subset)",
                           "pennylane (static subset)"],
            max_qubits=MAX_STATEVECTOR_QUBITS, max_shots=1_000_000, native_gates=None,
            mid_circuit_measurement=True, reset=True, classical_feed_forward=True, noise_models=True,
            cancellation=True, queue_metadata=False, cost_visibility=True, state_access=True,
            result_retrieval=True, calibration_data=False, backend_discovery=True, cost_estimate_source="none",
            submission_idempotency="single_submit_guard", hybrid_jobs=False, gpu=False),
        status_note=f"Statevector ≤ {MAX_STATEVECTOR_QUBITS} qubits, density matrix ≤ {MAX_DENSITY_QUBITS} qubits.",
        verified_live=True,
    )

    def validate_credentials(self, creds):
        return {"ok": True, "account": "local"}

    def list_backends(self, creds):
        return [
            {"id": "statevector", "name": "Statevector simulator", "simulator": True, "max_qubits": MAX_STATEVECTOR_QUBITS,
             "status": "online", "description": "Exact pure-state evolution; seeded shot sampling."},
            {"id": "density_matrix", "name": "Density-matrix simulator", "simulator": True, "max_qubits": MAX_DENSITY_QUBITS,
             "status": "online", "description": "Mixed states with depolarising, bit/phase flip, amplitude/phase "
                                               "damping and readout noise (synthetic)."},
        ]

    def submit(self, creds, backend, circuit, shots, options):
        res = run(circuit, RunOptions(shots=shots, seed=options.get("seed"),
                                      method=backend if backend in ("statevector", "density_matrix") else "auto",
                                      noise=NoiseModel.from_dict(options.get("noise")),
                                      parameter_bindings=options.get("parameter_bindings") or {}))
        return SubmitResult(provider_job_id=f"local-{int(time.time() * 1000)}", raw_status="COMPLETED",
                            status="succeeded", result=res)


# ------------------------------------------------------------------- IBM
IBM_STATUS = {"queued": "submitted", "running": "running", "completed": "collecting", "failed": "failed",
              "cancelled": "cancelled", "cancelled - ran too long": "cancelled"}


def _decode_ndarray(encoded: str):
    import numpy as np
    blob = base64.standard_b64decode(encoded)
    try:
        blob = zlib.decompress(blob)
    except zlib.error:
        pass
    return np.load(io.BytesIO(blob), allow_pickle=False)


def _bitarray_counts(value: dict[str, Any]) -> dict[str, int]:
    """Decode a Qiskit Runtime ``BitArray`` (RuntimeEncoder JSON) into counts.

    Each shot is a big-endian byte row; its integer value written as a
    ``num_bits``-wide binary string gives classical bit 0 right-most — the same
    convention as ``BitArray.get_counts()``.
    """
    num_bits = int(value["num_bits"])
    arr = value["array"]
    if isinstance(arr, dict) and arr.get("__type__") == "ndarray":
        data = _decode_ndarray(arr["__value__"])
    else:
        raise ResultContractError("Unrecognised BitArray array encoding")
    if data.ndim != 2:
        raise ResultContractError("Only single-parameter-set (2-D) BitArrays are supported")
    counts: dict[str, int] = {}
    for row in data:
        k = format(int.from_bytes(bytes(row.tolist()), "big"), f"0{num_bits}b")[-num_bits:]
        counts[k] = counts.get(k, 0) + 1
    return counts


def _samples_counts(samples: list[str], num_bits: int) -> dict[str, int]:
    counts: dict[str, int] = {}
    for s in samples:
        k = format(int(s, 16), f"0{num_bits}b")
        if len(k) > num_bits:
            raise ResultContractError("Sample value exceeds the register width")
        counts[k] = counts.get(k, 0) + 1
    return counts


def parse_ibm_sampler_result(doc: Any) -> dict[str, dict[str, int]]:
    """Return ``{register_name: counts}`` for the first PUB of a SamplerV2 result.

    Supports the two documented JSON shapes: RuntimeEncoder ``PrimitiveResult``
    (BitArray as base64 ndarray) and the plain ``results[].data.<reg>.samples``
    hex-string form.  Anything else raises ``ResultContractError`` — results
    are never guessed.
    """
    if isinstance(doc, str):
        doc = json.loads(doc)
    if isinstance(doc, dict) and doc.get("__type__") == "PrimitiveResult":
        pubs = doc["__value__"]["pub_results"]
        if not pubs:
            raise ResultContractError("Result contains no PUB results")
        pub = pubs[0]["__value__"] if pubs[0].get("__type__") else pubs[0]
        data = pub["data"]
        fields = data["__value__"]["fields"] if isinstance(data, dict) and data.get("__type__") == "DataBin" else data
        out = {}
        for name, v in fields.items():
            if isinstance(v, dict) and v.get("__type__") == "BitArray":
                out[name] = _bitarray_counts(v["__value__"])
        if not out:
            raise ResultContractError("Result contains no BitArray registers")
        return out
    if isinstance(doc, dict) and isinstance(doc.get("results"), list) and doc["results"]:
        data = doc["results"][0].get("data") or {}
        out = {}
        for name, v in data.items():
            if isinstance(v, dict) and isinstance(v.get("samples"), list) and "num_bits" in v:
                out[name] = _samples_counts(v["samples"], int(v["num_bits"]))
        if out:
            return out
    raise ResultContractError("Unrecognised IBM result format")


class IBMQuantumAdapter(ProviderAdapter):
    """IBM Quantum Platform (IBM Cloud) adapter.

    Discovery, status, calibration (backend properties), result retrieval and
    cancellation use the documented REST API (IAM API key → bearer token,
    ``Service-CRN`` and ``IBM-API-Version`` headers).  Hardware submission
    needs circuits in the backend's ISA, which requires the Qiskit transpiler,
    so ``submit`` uses ``qiskit-ibm-runtime`` when installed in the worker image
    (``apps/worker/requirements-providers.txt``).  IBM's API has no client
    idempotency token: Q-Studio's single-submit guard prevents duplicates.
    """

    IAM_URL = "https://iam.cloud.ibm.com/identity/token"
    API_URLS = {"us-east": "https://quantum.cloud.ibm.com/api/v1", "eu-de": "https://eu-de.quantum.cloud.ibm.com/api/v1"}
    API_VERSION = os.environ.get("QSTUDIO_IBM_API_VERSION", "2025-05-01")
    info = ProviderInfo(
        id="ibm_quantum", name="IBM Quantum", paradigm="superconducting gate-model", support="adapter",
        route="IBM Quantum Platform REST API / Qiskit Runtime SamplerV2", hardware=True,
        description="Backend discovery, calibration snapshots, status, result retrieval and cancellation via REST; "
                    "Sampler submission via qiskit-ibm-runtime in the worker image.",
        credential_fields=[{"name": "api_key", "label": "IBM Cloud API key", "secret": "true", "required": "true"},
                           {"name": "instance_crn", "label": "Service instance CRN", "secret": "false", "required": "true"},
                           {"name": "region", "label": "Region (us-east or eu-de)", "secret": "false", "required": "false"}],
        capabilities=Capabilities(program_types=["openqasm2 → ISA (Qiskit transpiler)"], max_qubits=None, max_shots=None,
                                  native_gates=None, mid_circuit_measurement=None, reset=None,
                                  classical_feed_forward=None, noise_models=False, cancellation=True,
                                  queue_metadata=True, cost_visibility=False, state_access=False,
                                  result_retrieval=True, calibration_data=True, backend_discovery=True,
                                  cost_estimate_source="rate_card", submission_idempotency="single_submit_guard",
                                  hybrid_jobs=False, gpu=False),
        status_note="Implemented against IBM's published REST API and verified with contract fixtures; "
                    "not yet verified with a live account.",
        docs_url="https://quantum.cloud.ibm.com/docs/api/qiskit-runtime-rest",
    )

    def __init__(self, http: Any = None, runtime_submit: Callable[..., SubmitResult] | None = None):
        self._http = http
        self._runtime_submit = runtime_submit
        self._tokens: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    @property
    def http(self):
        if self._http is None:
            import requests
            self._http = requests
        return self._http

    def _api(self, creds) -> str:
        return self.API_URLS.get((creds.get("region") or "us-east").strip(), self.API_URLS["us-east"])

    def _token(self, creds: dict[str, str]) -> str:
        if not creds.get("api_key"):
            raise ProviderError("IBM Cloud API key is required", "credentials_missing")
        key = hashlib.sha256(creds["api_key"].encode()).hexdigest()
        with self._lock:
            cached = self._tokens.get(key)
            if cached and cached[1] > time.time() + 60:
                return cached[0]
        r = self.http.post(self.IAM_URL, timeout=20, headers={"Content-Type": "application/x-www-form-urlencoded",
                                                              "Accept": "application/json"},
                           data={"grant_type": "urn:ibm:params:oauth:grant-type:apikey", "apikey": creds["api_key"]})
        if r.status_code != 200:
            if r.status_code in (400, 401, 403):
                raise ProviderError(f"IBM IAM rejected the API key (HTTP {r.status_code})", "credentials_invalid",
                                    False, r.status_code)
            raise http_error(r.status_code, "IBM IAM token exchange")
        body = r.json()
        tok = body["access_token"]
        with self._lock:
            self._tokens[key] = (tok, time.time() + float(body.get("expires_in", 3600)))
        return tok

    def _headers(self, creds):
        if not creds.get("instance_crn"):
            raise ProviderError("Service instance CRN is required", "credentials_missing")
        return {"Authorization": f"Bearer {self._token(creds)}", "Service-CRN": creds["instance_crn"],
                "IBM-API-Version": self.API_VERSION, "Accept": "application/json"}

    def _get(self, creds, path: str, action: str) -> Any:
        r = self.http.get(f"{self._api(creds)}{path}", headers=self._headers(creds), timeout=30)
        if r.status_code != 200:
            raise http_error(r.status_code, action)
        return r.json()

    def validate_credentials(self, creds):
        self._get(creds, "/backends", "Credential check")
        crn = creds.get("instance_crn", "")
        return {"ok": True, "account": (crn[:40] + "…") if len(crn) > 40 else crn, "token_type": "IAM bearer"}

    def list_backends(self, creds):
        data = self._get(creds, "/backends", "Backend discovery")
        items = data.get("devices", data if isinstance(data, list) else [])
        out = []
        for d in items:
            name = d if isinstance(d, str) else d.get("name")
            out.append({"id": name, "name": name, "simulator": False,
                        "status": (d.get("status") if isinstance(d, dict) else None),
                        "num_qubits": (d.get("qubits") or d.get("n_qubits")) if isinstance(d, dict) else None,
                        "retrieved_at": now_iso()})
        return out

    def describe_backend(self, creds, backend):
        cfg = self._get(creds, f"/backends/{backend}/configuration", "Backend configuration")
        try:
            st = self._get(creds, f"/backends/{backend}/status", "Backend status")
        except ProviderError as e:
            if e.code != "provider_not_found":
                raise
            st = {}
        return {"id": backend, "name": cfg.get("backend_name", backend), "simulator": bool(cfg.get("simulator", False)),
                "num_qubits": cfg.get("n_qubits"), "native_gates": cfg.get("basis_gates"),
                "max_shots": cfg.get("max_shots"), "max_experiments": cfg.get("max_experiments"),
                "coupling_map_edges": len(cfg["coupling_map"]) if isinstance(cfg.get("coupling_map"), list) else None,
                "status": st.get("status") or ("online" if st.get("state") is True else "offline" if st.get("state") is False else None),
                "status_message": st.get("message"), "queue_length": st.get("length_queue"),
                "retrieved_at": now_iso(), "raw": {"configuration": scrub(cfg), "status": scrub(st)}}

    def calibration(self, creds, backend):
        p = self._get(creds, f"/backends/{backend}/properties", "Backend properties")
        qubits = []
        for i, q in enumerate(p.get("qubits") or []):
            vals = {it.get("name"): it.get("value") for it in q if isinstance(it, dict)}
            units = {it.get("name"): it.get("unit") for it in q if isinstance(it, dict)}
            qubits.append({"qubit": i, "t1": vals.get("T1"), "t1_unit": units.get("T1"), "t2": vals.get("T2"),
                           "t2_unit": units.get("T2"), "readout_error": vals.get("readout_error"),
                           "frequency": vals.get("frequency"), "frequency_unit": units.get("frequency")})
        gates: dict[str, list[float]] = {}
        for g in p.get("gates") or []:
            for prm in g.get("parameters") or []:
                if prm.get("name") == "gate_error" and prm.get("value") is not None:
                    gates.setdefault(g.get("gate", "?"), []).append(prm["value"])
        return {"backend": backend, "provider_timestamp": p.get("last_update_date"), "retrieved_at": now_iso(),
                "qubits": qubits,
                "summary": {"median_t1": _median([q["t1"] for q in qubits]), "median_t2": _median([q["t2"] for q in qubits]),
                            "t_unit": next((q["t1_unit"] for q in qubits if q["t1_unit"]), None),
                            "median_readout_error": _median([q["readout_error"] for q in qubits]),
                            "median_gate_error": {k: _median(v) for k, v in gates.items()}},
                "source": "provider", "raw": scrub(p)}

    def submit(self, creds, backend, circuit, shots, options):
        if shots <= 0:
            raise ProviderError("Hardware execution needs at least one shot", "invalid_shots")
        if is_dynamic(circuit):
            raise ProviderError("Dynamic circuits (mid-circuit measurement, reset, feed-forward) are not yet supported "
                                "for IBM submission in Q-Studio", "unsupported_program")
        if self._runtime_submit is not None:
            return self._runtime_submit(creds, backend, circuit, shots, options)
        try:
            from qiskit import QuantumCircuit, transpile  # type: ignore
            from qiskit_ibm_runtime import QiskitRuntimeService, SamplerV2  # type: ignore
        except ImportError as exc:
            raise ProviderError("IBM hardware submission requires qiskit and qiskit-ibm-runtime in the worker "
                                "image (see apps/worker/requirements-providers.txt)", "sdk_missing") from exc
        qasm = to_openqasm(circuit, 2).code
        qc = QuantumCircuit.from_qasm_str(qasm)
        service = QiskitRuntimeService(channel="ibm_cloud", token=creds["api_key"], instance=creds["instance_crn"])
        be = service.backend(backend)
        isa = transpile(qc, backend=be, optimization_level=1)
        job = SamplerV2(mode=be).run([isa], shots=shots)
        return SubmitResult(provider_job_id=job.job_id(), raw_status=str(job.status()), status="submitted",
                            metadata={"transpiled_depth": isa.depth(), "transpiler": "qiskit optimization_level=1",
                                      "primitive": "SamplerV2"})

    def status(self, creds, provider_job_id):
        d = self._get(creds, f"/jobs/{provider_job_id}", "Job status")
        state = d.get("state") or {}
        raw = state.get("status") or d.get("status") or "Unknown"
        meta = {"reason": state.get("reason"), "reason_code": state.get("reason_code"),
                "queue_position": d.get("queue_info", {}).get("position") if isinstance(d.get("queue_info"), dict) else None,
                "usage_seconds": (d.get("usage") or {}).get("quantum_seconds") if isinstance(d.get("usage"), dict) else None}
        return SubmitResult(provider_job_id, raw, IBM_STATUS.get(str(raw).lower(), "unknown"),
                            metadata={k: v for k, v in meta.items() if v is not None})

    def fetch_result(self, creds, provider_job_id, context):
        st = self.status(creds, provider_job_id)
        if st.status != "collecting":
            raise ProviderError(f"Results are not available while the provider job is {st.raw_status}", "not_completed")
        r = self.http.get(f"{self._api(creds)}/jobs/{provider_job_id}/results", headers=self._headers(creds), timeout=60)
        if r.status_code != 200:
            raise http_error(r.status_code, "Result retrieval")
        try:
            doc = r.json()
        except ValueError as exc:
            raise ResultContractError("IBM returned a non-JSON result document") from exc
        registers = parse_ibm_sampler_result(doc)
        num_clbits = context.get("num_clbits")
        if len(registers) == 1:
            counts = next(iter(registers.values()))
            mapping = "Qiskit BitArray order (classical bit 0 right-most); single classical register"
            return hardware_result(provider_id=self.info.id, backend=context["backend"], provider_job_id=provider_job_id,
                                   shots_requested=context["shots"], counts=counts, num_clbits=num_clbits,
                                   raw_status=st.raw_status, mapping=mapping, provider_metadata=st.metadata)
        return _multi_register(self.info.id, context, provider_job_id, st, registers)

    def cancel(self, creds, provider_job_id):
        r = self.http.post(f"{self._api(creds)}/jobs/{provider_job_id}/cancel", headers=self._headers(creds), timeout=30)
        if r.status_code in (200, 204):
            return True
        raise http_error(r.status_code, "Cancellation")


def _multi_register(pid, context, provider_job_id, st, registers):
    """Several classical registers: keep each register's counts; no combined histogram is invented."""
    doc = hardware_result(provider_id=pid, backend=context["backend"], provider_job_id=provider_job_id,
                          shots_requested=context["shots"], counts=next(iter(registers.values())),
                          raw_status=st.raw_status, mapping="first register shown; see register_counts",
                          register_counts=registers, provider_metadata=st.metadata)
    return doc


# ----------------------------------------------------------------- Braket
BRAKET_STATUS = {"CREATED": "submitted", "QUEUED": "submitted", "RUNNING": "running", "COMPLETED": "collecting",
                 "FAILED": "failed", "CANCELLING": "running", "CANCELLED": "cancelled"}


def braket_counts(measurements: list[list[int]], measured_qubits: list[int],
                  cmap: dict[int, int] | None, num_clbits: int | None) -> tuple[dict[str, int], str]:
    """Re-key Braket per-shot measurements to Q-Studio bitstrings.

    Braket reports ``measurements[shot][k]`` for qubit ``measuredQubits[k]``.
    With a terminal measurement map ``{clbit: qubit}`` the classical register
    is rebuilt exactly; otherwise bitstrings are in measured-qubit order with
    the lowest qubit right-most (and the mapping says so).
    """
    pos = {q: k for k, q in enumerate(measured_qubits)}
    counts: dict[str, int] = {}
    if cmap:
        width = num_clbits or (max(cmap) + 1)
        missing = [q for q in cmap.values() if q not in pos]
        if missing:
            raise ResultContractError(f"Provider did not report measurements for qubits {missing}")
        unmapped = [c for c in range(width) if c not in cmap]
        if unmapped:
            raise ResultContractError(f"Classical bits {unmapped} are not written by any measurement")
        for shot in measurements:
            bits = ["0"] * width
            for c, q in cmap.items():
                bits[width - 1 - c] = str(int(shot[pos[q]]))
            k = "".join(bits)
            counts[k] = counts.get(k, 0) + 1
        return counts, "classical register rebuilt from terminal measurements (classical bit 0 right-most)"
    order = sorted(measured_qubits)
    for shot in measurements:
        k = "".join(str(int(shot[pos[q]])) for q in reversed(order))
        counts[k] = counts.get(k, 0) + 1
    return counts, "measured-qubit order (lowest measured qubit right-most); no classical map available"


class AmazonBraketAdapter(ProviderAdapter):
    """Amazon Braket adapter (boto3, OpenQASM 3 task programs).

    Multi-tenant safety: tasks run in the *customer's* AWS account through an
    IAM role the customer creates, assumed with an ExternalId unique to the
    Q-Studio connection (confused-deputy protection).  Ambient platform
    credentials are refused unless the operator sets
    ``QSTUDIO_BRAKET_ALLOW_AMBIENT_CREDENTIALS=1`` for a single-tenant install.
    Braket's ``clientToken`` makes submission idempotent per Q-Studio job.
    """

    info = ProviderInfo(
        id="amazon_braket", name="Amazon Braket", paradigm="multiple (gate-model)", support="adapter",
        route="AWS Braket API (boto3) with OpenQASM 3 programs", hardware=True,
        description="Device discovery and calibration, task creation, status with queue position, cancellation and "
                    "S3 result retrieval.",
        credential_fields=[{"name": "role_arn", "label": "IAM role ARN to assume", "secret": "false", "required": "true"},
                           {"name": "region", "label": "AWS region", "secret": "false", "required": "true"},
                           {"name": "s3_bucket", "label": "Results S3 bucket (must start with amazon-braket-)",
                            "secret": "false", "required": "true"},
                           {"name": "s3_prefix", "label": "Results S3 prefix", "secret": "false", "required": "false"},
                           {"name": "aws_access_key_id", "label": "Access key ID used to assume the role (optional)",
                            "secret": "true", "required": "false"},
                           {"name": "aws_secret_access_key", "label": "Secret access key (optional)", "secret": "true",
                            "required": "false"}],
        capabilities=Capabilities(program_types=["openqasm3"], max_qubits=None, max_shots=None, native_gates=None,
                                  mid_circuit_measurement=None, reset=None, classical_feed_forward=None,
                                  noise_models=None, cancellation=True, queue_metadata=True, cost_visibility=False,
                                  state_access=False, result_retrieval=True, calibration_data=True,
                                  backend_discovery=True, cost_estimate_source="rate_card",
                                  submission_idempotency="provider_token", hybrid_jobs=False, gpu=False),
        status_note="Implemented against the Braket API and verified with contract fixtures; requires boto3 in the "
                    "worker image and a customer IAM role. Not yet verified against a live account.",
        docs_url="https://docs.aws.amazon.com/braket/",
    )

    def __init__(self, session_factory: Callable[[dict[str, str]], tuple[Any, Any]] | None = None):
        self._factory = session_factory

    @staticmethod
    def external_id(creds: dict[str, str]) -> str | None:
        cid = creds.get("_connection_id")
        return f"qstudio-{cid}" if cid else None

    def _clients(self, creds):
        if self._factory is not None:
            return self._factory(creds)
        try:
            import boto3  # type: ignore
        except ImportError as exc:
            raise ProviderError("boto3 is not installed in this runtime", "sdk_missing") from exc
        region = creds.get("region") or "us-east-1"
        base = {}
        if creds.get("aws_access_key_id") and creds.get("aws_secret_access_key"):
            base = {"aws_access_key_id": creds["aws_access_key_id"], "aws_secret_access_key": creds["aws_secret_access_key"]}
        if creds.get("role_arn"):
            sts = boto3.client("sts", region_name=region, **base)
            kw = {"RoleArn": creds["role_arn"], "RoleSessionName": "qstudio-braket", "DurationSeconds": 900}
            if self.external_id(creds):
                kw["ExternalId"] = self.external_id(creds)
            c = sts.assume_role(**kw)["Credentials"]
            sess = {"aws_access_key_id": c["AccessKeyId"], "aws_secret_access_key": c["SecretAccessKey"],
                    "aws_session_token": c["SessionToken"]}
        elif base:
            sess = base
        elif os.environ.get("QSTUDIO_BRAKET_ALLOW_AMBIENT_CREDENTIALS") == "1":
            sess = {}
        else:
            raise ProviderError("An IAM role ARN is required: Q-Studio does not run Braket tasks on platform credentials",
                                "credentials_missing")
        return boto3.client("braket", region_name=region, **sess), boto3.client("s3", region_name=region, **sess)

    def _call(self, _what: str, fn, *a, **kw):
        action = _what
        try:
            return fn(*a, **kw)
        except ProviderError:
            raise
        except Exception as e:  # botocore ClientError and friends; never echo the message (may contain ARNs/keys)
            code = ""
            resp = getattr(e, "response", None)
            if isinstance(resp, dict):
                code = (resp.get("Error") or {}).get("Code", "")
                status = (resp.get("ResponseMetadata") or {}).get("HTTPStatusCode")
            else:
                status = None
            if code in ("ThrottlingException", "TooManyRequestsException") or status == 429:
                raise ProviderError(f"{action}: rate limited by AWS", "rate_limited", True, 429) from e
            if code in ("AccessDeniedException", "UnrecognizedClientException", "ExpiredTokenException",
                        "InvalidClientTokenId", "AccessDenied"):
                raise ProviderError(f"{action}: AWS rejected the credentials ({code})", "credentials_invalid") from e
            if code in ("ResourceNotFoundException", "NoSuchKey", "NoSuchBucket"):
                raise ProviderError(f"{action}: not found at AWS ({code})", "provider_not_found") from e
            if code in ("ValidationException", "DeviceOfflineException", "DeviceRetiredException",
                        "ServiceQuotaExceededException"):
                raise ProviderError(f"{action}: AWS rejected the request ({code})", "provider_rejected") from e
            if code in ("InternalServiceException", "ServiceUnavailable", "InternalError") or (status or 0) >= 500:
                raise ProviderError(f"{action}: AWS service unavailable", "provider_unavailable", True) from e
            raise ProviderError(f"{action}: {type(e).__name__}{f' ({code})' if code else ''}", "provider_error") from e

    def validate_credentials(self, creds):
        braket, _ = self._clients(creds)
        self._call("Credential check", braket.search_devices, filters=[], maxResults=1)
        return {"ok": True, "account": creds.get("role_arn") or "access key", "region": creds.get("region"),
                "external_id": self.external_id(creds)}

    def list_backends(self, creds):
        braket, _ = self._clients(creds)
        res = self._call("Device discovery", braket.search_devices, filters=[])
        return [{"id": d["deviceArn"], "name": d["deviceName"], "provider": d.get("providerName"),
                 "simulator": d.get("deviceType") == "SIMULATOR", "status": d.get("deviceStatus"),
                 "retrieved_at": now_iso()} for d in res.get("devices", [])]

    def _device(self, creds, backend):
        braket, _ = self._clients(creds)
        d = self._call("Device details", braket.get_device, deviceArn=backend)
        caps = d.get("deviceCapabilities")
        if isinstance(caps, str):
            caps = json.loads(caps)
        return d, caps or {}

    def describe_backend(self, creds, backend):
        d, caps = self._device(creds, backend)
        paradigm = caps.get("paradigm") or {}
        service = caps.get("service") or {}
        queues = {q.get("queue"): q.get("queueSize") for q in d.get("deviceQueueInfo") or [] if isinstance(q, dict)}
        shots = service.get("shotsRange") or [None, None]
        ops = (caps.get("action") or {}).get("braket.ir.openqasm.program", {})
        return {"id": backend, "name": d.get("deviceName"), "provider": d.get("providerName"),
                "simulator": d.get("deviceType") == "SIMULATOR", "status": d.get("deviceStatus"),
                "num_qubits": paradigm.get("qubitCount"), "native_gates": paradigm.get("nativeGateSet"),
                "supported_operations": ops.get("supportedOperations"), "min_shots": shots[0], "max_shots": shots[1],
                "queue_length": queues.get("QUANTUM_TASKS_QUEUE"), "queues": queues or None,
                "retrieved_at": now_iso(), "raw": scrub({"device": {k: v for k, v in d.items() if k != "deviceCapabilities"},
                                                          "capabilities": caps})}

    def calibration(self, creds, backend):
        d, caps = self._device(creds, backend)
        std = caps.get("standardized") or {}
        one = std.get("oneQubitProperties") or {}
        two = std.get("twoQubitProperties") or {}
        qubits = []
        for q, props in sorted(one.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0):
            fid = {f.get("fidelityType", {}).get("name"): f.get("fidelity") for f in props.get("oneQubitFidelity") or []}
            qubits.append({"qubit": int(q) if str(q).isdigit() else q,
                           "t1": (props.get("T1") or {}).get("value"), "t1_unit": (props.get("T1") or {}).get("unit"),
                           "t2": (props.get("T2") or {}).get("value"), "t2_unit": (props.get("T2") or {}).get("unit"),
                           "readout_fidelity": fid.get("READOUT"), "one_qubit_fidelity": fid.get("RANDOMIZED_BENCHMARKING")})
        pair_fid = []
        for props in two.values():
            for f in props.get("twoQubitGateFidelity") or []:
                if f.get("fidelity") is not None:
                    pair_fid.append(f["fidelity"])
        if not one and not two:
            return {"backend": backend, "provider_timestamp": (caps.get("service") or {}).get("updatedAt"),
                    "retrieved_at": now_iso(), "qubits": [], "summary": None, "source": "provider",
                    "note": "This device does not publish standardized calibration data.", "raw": scrub(caps.get("provider"))}
        return {"backend": backend, "provider_timestamp": (caps.get("service") or {}).get("updatedAt"),
                "retrieved_at": now_iso(), "qubits": qubits,
                "summary": {"median_t1": _median([q["t1"] for q in qubits]), "median_t2": _median([q["t2"] for q in qubits]),
                            "t_unit": next((q["t1_unit"] for q in qubits if q["t1_unit"]), None),
                            "median_readout_fidelity": _median([q["readout_fidelity"] for q in qubits]),
                            "median_two_qubit_fidelity": _median(pair_fid)},
                "source": "provider", "raw": scrub({"standardized": std})}

    def submit(self, creds, backend, circuit, shots, options):
        if shots <= 0:
            raise ProviderError("Hardware execution needs at least one shot", "invalid_shots")
        if is_dynamic(circuit):
            raise ProviderError("Dynamic circuits are not supported for Braket submission in Q-Studio", "unsupported_program")
        if not str(creds.get("s3_bucket", "")).startswith("amazon-braket-"):
            raise ProviderError("Braket requires a results bucket whose name starts with 'amazon-braket-'", "config")
        if not options.get("idempotency_key"):
            raise ProviderError("An idempotency key is required for Braket submission", "config")
        program = to_openqasm(circuit, 3).code
        action = {"braketSchemaHeader": {"name": "braket.ir.openqasm.program", "version": "1"}, "source": program}
        braket, _ = self._clients(creds)
        r = self._call("Task creation", braket.create_quantum_task,
                       deviceArn=backend, shots=shots, action=json.dumps(action),
                       outputS3Bucket=creds["s3_bucket"], outputS3KeyPrefix=creds.get("s3_prefix") or "qstudio",
                       clientToken=str(options["idempotency_key"])[:64])
        return SubmitResult(provider_job_id=r["quantumTaskArn"], raw_status=r.get("status", "CREATED"), status="submitted",
                            metadata={"program_format": "openqasm3", "program_sha256":
                                      "sha256:" + hashlib.sha256(program.encode()).hexdigest()})

    def status(self, creds, provider_job_id):
        braket, _ = self._clients(creds)
        r = self._call("Task status", braket.get_quantum_task, quantumTaskArn=provider_job_id,
                       additionalAttributeNames=["QueueInfo"])
        raw = r["status"]
        qi = r.get("queueInfo") or {}
        meta = {"queue_position": qi.get("position"), "queue": qi.get("queue"), "failure_reason": r.get("failureReason")}
        return SubmitResult(provider_job_id, raw, BRAKET_STATUS.get(raw, "unknown"),
                            metadata={k: v for k, v in meta.items() if v is not None})

    def fetch_result(self, creds, provider_job_id, context):
        braket, s3 = self._clients(creds)
        task = self._call("Task status", braket.get_quantum_task, quantumTaskArn=provider_job_id)
        if task.get("status") != "COMPLETED":
            raise ProviderError(f"Results are not available while the task is {task.get('status')}", "not_completed")
        bucket, directory = task.get("outputS3Bucket"), task.get("outputS3Directory")
        if not bucket or not directory:
            raise ResultContractError("The task does not report an S3 output location")
        obj = self._call("Result download", s3.get_object, Bucket=bucket, Key=f"{directory.rstrip('/')}/results.json")
        try:
            doc = json.loads(obj["Body"].read())
        except ValueError as exc:
            raise ResultContractError("results.json is not valid JSON") from exc
        header = (doc.get("braketSchemaHeader") or {}).get("name", "")
        if header and "gate_model_task_result" not in header:
            raise ResultContractError(f"Unsupported Braket result schema {header}")
        measured = doc.get("measuredQubits")
        meta = {"task_metadata": scrub({k: v for k, v in (doc.get("taskMetadata") or {}).items()
                                         if k in ("id", "shots", "deviceId", "createdAt", "endedAt", "status")}),
                "output_s3": f"s3://{bucket}/{directory}"}
        simulator = "device/quantum-simulator/" in str(context.get("backend", ""))
        if doc.get("measurements") is not None:
            if not isinstance(measured, list):
                raise ResultContractError("Result has measurements but no measuredQubits")
            counts, mapping = braket_counts(doc["measurements"], measured, context.get("measurement_map"),
                                            context.get("num_clbits"))
            return hardware_result(provider_id=self.info.id, backend=context["backend"], provider_job_id=provider_job_id,
                                   shots_requested=context["shots"], counts=counts, raw_status="COMPLETED",
                                   mapping=mapping, provider_metadata=meta,
                                   executed_on="provider_simulator" if simulator else "hardware")
        if doc.get("measurementProbabilities") is not None:
            probs = {"".join(reversed(k)): v for k, v in doc["measurementProbabilities"].items()}
            return hardware_result(provider_id=self.info.id, backend=context["backend"], provider_job_id=provider_job_id,
                                   shots_requested=context["shots"], probabilities=probs, raw_status="COMPLETED",
                                   mapping="provider-reported probabilities over measured qubits (lowest right-most)",
                                   provider_metadata=meta, executed_on="provider_simulator" if simulator else "hardware")
        raise ResultContractError("results.json contains neither measurements nor measurementProbabilities")

    def cancel(self, creds, provider_job_id):
        braket, _ = self._clients(creds)
        self._call("Cancellation", braket.cancel_quantum_task, quantumTaskArn=provider_job_id,
                   clientToken=hashlib.sha256(f"cancel:{provider_job_id}".encode()).hexdigest()[:64])
        return True


def _unsupported(pid: str, name: str, paradigm: str, route: str, docs: str) -> ProviderInfo:
    return ProviderInfo(
        id=pid, name=name, paradigm=paradigm, support="unsupported", route=route, hardware=True,
        description="Listed for discovery only. No adapter is implemented in this build.",
        credential_fields=[],
        capabilities=Capabilities(program_types=[], max_qubits=None, max_shots=None, native_gates=None,
                                  mid_circuit_measurement=None, reset=None, classical_feed_forward=None,
                                  noise_models=None, cancellation=None, queue_metadata=None, cost_visibility=None,
                                  state_access=False),
        status_note="Adapter not implemented — see BUILD_STATUS.md for the roadmap.", docs_url=docs)


CATALOGUE_ONLY = [
    _unsupported("azure_quantum", "Azure Quantum", "multiple", "Azure Quantum workspace job API",
                 "https://learn.microsoft.com/en-us/azure/quantum"),
    _unsupported("quantinuum", "Quantinuum", "trapped-ion", "Nexus / pytket", "https://docs.quantinuum.com/nexus/"),
    _unsupported("rigetti", "Rigetti", "superconducting", "QCS / pyQuil", "https://docs.rigetti.com/"),
    _unsupported("ionq", "IonQ", "trapped-ion", "IonQ API / Braket / Azure", "https://docs.ionq.com/"),
    _unsupported("dwave", "D-Wave", "quantum annealing (QUBO/Ising)", "Ocean / Leap", "https://docs.ocean.dwavesys.com/"),
    _unsupported("pasqal", "Pasqal", "neutral atom (analog/pulse)", "Pulser / Pasqal Cloud", "https://docs.pasqal.com/pulser/"),
    _unsupported("cuda_q", "NVIDIA CUDA-Q", "GPU simulation / QPU plugins", "CUDA-Q runtime",
                 "https://nvidia.github.io/cuda-quantum/"),
]

ADAPTERS: dict[str, ProviderAdapter] = {
    "qstudio_local": LocalSimulatorAdapter(),
    "ibm_quantum": IBMQuantumAdapter(),
    "amazon_braket": AmazonBraketAdapter(),
}


def provider_catalogue() -> list[dict[str, Any]]:
    return [a.info.to_dict() for a in ADAPTERS.values()] + [i.to_dict() for i in CATALOGUE_ONLY]


def get_adapter(provider_id: str) -> ProviderAdapter:
    if provider_id not in ADAPTERS:
        raise ProviderError(f"No adapter is implemented for provider '{provider_id}'", "unsupported")
    return ADAPTERS[provider_id]
