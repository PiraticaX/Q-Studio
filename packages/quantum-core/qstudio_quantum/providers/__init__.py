"""Provider adapter architecture.

Every provider exposes a machine-readable capability profile.  The
``support`` label follows the product specification (§2.3):

* ``native``       – implemented and tested in this repository
* ``adapter``      – implemented against the provider's documented API, but not
                     yet verified against a live account (credentials required)
* ``experimental`` – feature-flagged
* ``read_only``    – metadata/results only
* ``unsupported``  – no adapter in this build

"Unknown is not the same as supported": capabilities that have not been
verified are reported as ``None``.
"""
from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..generators import to_openqasm
from ..qsir import Circuit
from ..simulator import MAX_DENSITY_QUBITS, MAX_STATEVECTOR_QUBITS, NoiseModel, RunOptions, run


class ProviderError(RuntimeError):
    def __init__(self, message: str, code: str = "provider_error", retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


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

    def to_dict(self) -> dict[str, Any]:
        d = self.__dict__.copy()
        d["capabilities"] = self.capabilities.__dict__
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

    @abstractmethod
    def validate_credentials(self, creds: dict[str, str]) -> dict[str, Any]: ...

    @abstractmethod
    def list_backends(self, creds: dict[str, str]) -> list[dict[str, Any]]: ...

    @abstractmethod
    def submit(self, creds: dict[str, str], backend: str, circuit: Circuit, shots: int,
               options: dict[str, Any]) -> SubmitResult: ...

    def status(self, creds: dict[str, str], provider_job_id: str) -> SubmitResult:
        raise ProviderError("Status polling is not supported by this provider", "not_supported")

    def cancel(self, creds: dict[str, str], provider_job_id: str) -> bool:
        raise ProviderError("Cancellation is not supported by this provider", "not_supported")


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
            cancellation=True, queue_metadata=False, cost_visibility=True, state_access=True),
        status_note=f"Statevector ≤ {MAX_STATEVECTOR_QUBITS} qubits, density matrix ≤ {MAX_DENSITY_QUBITS} qubits.",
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
class IBMQuantumAdapter(ProviderAdapter):
    """IBM Quantum Platform (IBM Cloud) REST adapter.

    Credential validation and backend discovery use the documented REST API
    (IAM API-key → bearer token, ``GET /v1/backends``).  Hardware submission
    requires circuits in the backend's ISA, which needs the Qiskit transpiler:
    it is delegated to ``qiskit-ibm-runtime`` when that package is installed in
    the worker image.
    """

    IAM_URL = "https://iam.cloud.ibm.com/identity/token"
    API_URL = "https://quantum.cloud.ibm.com/api/v1"
    info = ProviderInfo(
        id="ibm_quantum", name="IBM Quantum", paradigm="superconducting gate-model", support="adapter",
        route="IBM Quantum Platform REST API / Qiskit Runtime", hardware=True,
        description="Backend discovery via REST; Sampler jobs via qiskit-ibm-runtime in the worker image.",
        credential_fields=[{"name": "api_key", "label": "IBM Cloud API key", "secret": "true"},
                           {"name": "instance_crn", "label": "Service instance CRN", "secret": "false"}],
        capabilities=Capabilities(program_types=["openqasm3 (ISA)"], max_qubits=None, max_shots=None,
                                  native_gates=None, mid_circuit_measurement=None, reset=None,
                                  classical_feed_forward=None, noise_models=False, cancellation=True,
                                  queue_metadata=None, cost_visibility=None, state_access=False),
        status_note="Implemented against IBM's published API; not yet verified with a live account.",
        docs_url="https://quantum.cloud.ibm.com/docs",
    )

    def _token(self, creds: dict[str, str]) -> str:
        import requests
        if not creds.get("api_key"):
            raise ProviderError("IBM Cloud API key is required", "credentials_missing")
        r = requests.post(self.IAM_URL, timeout=20, headers={"Content-Type": "application/x-www-form-urlencoded"},
                          data={"grant_type": "urn:ibm:params:oauth:grant-type:apikey", "apikey": creds["api_key"]})
        if r.status_code != 200:
            raise ProviderError(f"IBM IAM rejected the API key (HTTP {r.status_code})", "credentials_invalid")
        return r.json()["access_token"]

    def _headers(self, creds):
        if not creds.get("instance_crn"):
            raise ProviderError("Service instance CRN is required", "credentials_missing")
        return {"Authorization": f"Bearer {self._token(creds)}", "Service-CRN": creds["instance_crn"],
                "Accept": "application/json"}

    def validate_credentials(self, creds):
        h = self._headers(creds)
        return {"ok": True, "account": creds.get("instance_crn", "")[:40] + "…", "token_type": "IAM bearer",
                "headers_checked": sorted(h)}

    def list_backends(self, creds):
        import requests
        r = requests.get(f"{self.API_URL}/backends", headers=self._headers(creds), timeout=30)
        if r.status_code != 200:
            raise ProviderError(f"Backend discovery failed (HTTP {r.status_code})", "provider_http", r.status_code >= 500)
        data = r.json()
        items = data.get("devices", data if isinstance(data, list) else [])
        out = []
        for d in items:
            name = d if isinstance(d, str) else d.get("name")
            out.append({"id": name, "name": name, "simulator": False, "raw": d if isinstance(d, dict) else None,
                        "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        return out

    def submit(self, creds, backend, circuit, shots, options):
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
                            metadata={"transpiled_depth": isa.depth()})

    def status(self, creds, provider_job_id):
        import requests
        r = requests.get(f"{self.API_URL}/jobs/{provider_job_id}", headers=self._headers(creds), timeout=30)
        if r.status_code != 200:
            raise ProviderError(f"Job status failed (HTTP {r.status_code})", "provider_http", r.status_code >= 500)
        raw = r.json().get("status", "Unknown")
        mapping = {"Queued": "queued", "Running": "running", "Completed": "collecting", "Failed": "failed",
                   "Cancelled": "cancelled"}
        return SubmitResult(provider_job_id, raw, mapping.get(raw, "unknown"))

    def cancel(self, creds, provider_job_id):
        import requests
        r = requests.post(f"{self.API_URL}/jobs/{provider_job_id}/cancel", headers=self._headers(creds), timeout=30)
        return r.status_code in (200, 204)


# ----------------------------------------------------------------- Braket
class AmazonBraketAdapter(ProviderAdapter):
    """Amazon Braket adapter using boto3 and OpenQASM 3 task programs."""

    info = ProviderInfo(
        id="amazon_braket", name="Amazon Braket", paradigm="multiple (gate-model, analog)", support="adapter",
        route="AWS Braket API (boto3) with OpenQASM 3 programs", hardware=True,
        description="Device search, task creation, status, cancellation and S3 result retrieval.",
        credential_fields=[{"name": "role_arn", "label": "IAM role ARN to assume (recommended)", "secret": "false"},
                           {"name": "region", "label": "AWS region", "secret": "false"},
                           {"name": "s3_bucket", "label": "Results S3 bucket (must start with amazon-braket-)", "secret": "false"},
                           {"name": "s3_prefix", "label": "Results S3 prefix", "secret": "false"}],
        capabilities=Capabilities(program_types=["openqasm3"], max_qubits=None, max_shots=None, native_gates=None,
                                  mid_circuit_measurement=None, reset=None, classical_feed_forward=None,
                                  noise_models=None, cancellation=True, queue_metadata=None, cost_visibility=None,
                                  state_access=False),
        status_note="Implemented against the Braket API; requires boto3 in the worker image and an AWS account. "
                    "Not yet verified against a live account.",
        docs_url="https://docs.aws.amazon.com/braket/",
    )

    def _client(self, creds):
        try:
            import boto3  # type: ignore
        except ImportError as exc:
            raise ProviderError("boto3 is not installed in this runtime", "sdk_missing") from exc
        region = creds.get("region") or "us-east-1"
        if creds.get("role_arn"):
            sts = boto3.client("sts", region_name=region)
            c = sts.assume_role(RoleArn=creds["role_arn"], RoleSessionName="qstudio-braket")["Credentials"]
            return boto3.client("braket", region_name=region, aws_access_key_id=c["AccessKeyId"],
                                aws_secret_access_key=c["SecretAccessKey"], aws_session_token=c["SessionToken"])
        return boto3.client("braket", region_name=region)

    def validate_credentials(self, creds):
        self._client(creds).search_devices(filters=[], maxResults=1)
        return {"ok": True, "account": creds.get("role_arn") or "task role", "region": creds.get("region")}

    def list_backends(self, creds):
        res = self._client(creds).search_devices(filters=[])
        return [{"id": d["deviceArn"], "name": d["deviceName"], "provider": d.get("providerName"),
                 "simulator": d.get("deviceType") == "SIMULATOR", "status": d.get("deviceStatus"),
                 "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())} for d in res.get("devices", [])]

    def submit(self, creds, backend, circuit, shots, options):
        if not str(creds.get("s3_bucket", "")).startswith("amazon-braket-"):
            raise ProviderError("Braket requires a results bucket whose name starts with 'amazon-braket-'", "config")
        program = to_openqasm(circuit, 3).code
        action = {"braketSchemaHeader": {"name": "braket.ir.openqasm.program", "version": "1"}, "source": program}
        r = self._client(creds).create_quantum_task(
            deviceArn=backend, shots=shots, action=json.dumps(action),
            outputS3Bucket=creds["s3_bucket"], outputS3KeyPrefix=creds.get("s3_prefix") or "qstudio",
            clientToken=options.get("idempotency_key") or str(time.time()))
        return SubmitResult(provider_job_id=r["quantumTaskArn"], raw_status=r.get("status", "CREATED"), status="submitted")

    def status(self, creds, provider_job_id):
        r = self._client(creds).get_quantum_task(quantumTaskArn=provider_job_id)
        raw = r["status"]
        mapping = {"CREATED": "submitted", "QUEUED": "queued", "RUNNING": "running", "COMPLETED": "collecting",
                   "FAILED": "failed", "CANCELLING": "running", "CANCELLED": "cancelled"}
        return SubmitResult(provider_job_id, raw, mapping.get(raw, "unknown"),
                            metadata={"output_s3": r.get("outputS3Directory")})

    def cancel(self, creds, provider_job_id):
        self._client(creds).cancel_quantum_task(quantumTaskArn=provider_job_id, clientToken=str(time.time()))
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
