"""Mocked provider transports backed by contract fixtures.

No test ever reaches a real provider: IBM adapters get ``FakeIBMHttp`` (a
``requests``-like object) and Braket adapters get ``FakeBraket`` through the
adapter's ``session_factory`` hook.
"""
from __future__ import annotations

import base64
import io
import json
import zlib
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parent / "providers"


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


class Resp:
    def __init__(self, status: int, body: Any = None):
        self.status_code = status
        self._body = body
        self.text = json.dumps(body) if body is not None else ""

    def json(self):
        if isinstance(self._body, (dict, list)):
            return self._body
        raise ValueError("not json")


class FakeIBMHttp:
    """Serves IBM Quantum REST fixtures. Routes can be overridden per test."""

    def __init__(self, api_key: str = "ibm-secret-key-123"):
        self.api_key = api_key
        self.calls: list[tuple[str, str]] = []
        self.job_states = ["ibm_job_queued.json", "ibm_job_running.json", "ibm_job_completed.json"]
        self.results: Any = fixture("ibm_results_samples.json")
        self.overrides: dict[str, Resp] = {}
        self.cancelled: list[str] = []
        self.iam_calls = 0

    def post(self, url, headers=None, data=None, json=None, timeout=None):  # noqa: A002
        self.calls.append(("POST", url))
        if "iam.cloud.ibm.com" in url:
            self.iam_calls += 1
            if data.get("apikey") != self.api_key:
                return Resp(400, {"errorCode": "BXNIM0415E", "errorMessage": "Provided API key could not be found."})
            return Resp(200, {"access_token": "bearer-token-xyz", "expires_in": 3600})
        self._auth(headers)
        if url.endswith("/cancel"):
            self.cancelled.append(url.split("/jobs/")[1].split("/")[0])
            return self.overrides.get("cancel", Resp(204))
        return Resp(404, {})

    def _auth(self, headers):
        assert headers["Authorization"] == "Bearer bearer-token-xyz"
        assert headers["Service-CRN"] and headers["IBM-API-Version"]

    def get(self, url, headers=None, timeout=None, params=None):
        self.calls.append(("GET", url))
        self._auth(headers)
        path = url.split("/api/v1", 1)[1]
        for key, resp in self.overrides.items():
            if key in path:
                return resp
        if path == "/backends":
            return Resp(200, fixture("ibm_backends.json"))
        if path.endswith("/configuration"):
            return Resp(200, fixture("ibm_configuration.json"))
        if path.endswith("/status") and path.startswith("/backends"):
            return Resp(200, fixture("ibm_status.json"))
        if path.endswith("/properties"):
            return Resp(200, fixture("ibm_properties.json"))
        if path.endswith("/results"):
            return Resp(200, self.results)
        if path.startswith("/jobs/"):
            name = self.job_states[0] if len(self.job_states) == 1 else self.job_states.pop(0)
            return Resp(200, fixture(name))
        return Resp(404, {})


def ibm_bitarray_result(rows: list[list[int]], num_bits: int, register: str = "c") -> dict:
    """Encode a SamplerV2 PrimitiveResult exactly as qiskit-ibm-runtime's RuntimeEncoder does
    (np.save → zlib → base64 for ndarrays)."""
    import numpy as np
    buf = io.BytesIO()
    np.save(buf, np.array(rows, dtype=np.uint8), allow_pickle=False)
    enc = base64.standard_b64encode(zlib.compress(buf.getvalue())).decode()
    return {"__type__": "PrimitiveResult", "__value__": {"pub_results": [{"__type__": "SamplerPubResult", "__value__": {
        "data": {"__type__": "DataBin", "__value__": {"field_names": [register], "shape": [], "fields": {
            register: {"__type__": "BitArray", "__value__": {"array": {"__type__": "ndarray", "__value__": enc},
                                                             "num_bits": num_bits}}}}},
        "metadata": {"circuit_metadata": {}}}}], "metadata": {"version": 2}}}


class ClientError(Exception):
    """Shape-compatible stand-in for botocore.exceptions.ClientError."""

    def __init__(self, code: str, status: int = 400, message: str = "boom arn:aws:iam::123456789012:role/secret"):
        super().__init__(f"An error occurred ({code}): {message}")
        self.response = {"Error": {"Code": code, "Message": message}, "ResponseMetadata": {"HTTPStatusCode": status}}


class _Body:
    def __init__(self, data: bytes):
        self._d = data

    def read(self):
        return self._d


class FakeBraket:
    """In-memory Braket + S3. ``clientToken`` idempotency mirrors the real service."""

    def __init__(self):
        self.tasks: dict[str, dict] = {}
        self.by_token: dict[str, str] = {}
        self.create_calls = 0
        self.cancel_calls = 0
        self.objects: dict[tuple[str, str], bytes] = {}
        self.status_sequence: list[str] = ["QUEUED", "RUNNING", "COMPLETED"]
        self.fail_create: Exception | None = None
        self.fail_status: Exception | None = None
        self.result_doc: Any = fixture("braket_results_measurements.json")
        self.write_results = True
        self.seen_creds: list[dict] = []

    # session factory for AmazonBraketAdapter
    def factory(self, creds):
        self.seen_creds.append(dict(creds))
        return self, self

    # --- braket
    def search_devices(self, filters, maxResults=None):  # noqa: N803
        d = fixture("braket_device.json")
        return {"devices": [{k: d[k] for k in ("deviceArn", "deviceName", "providerName", "deviceType", "deviceStatus")},
                            {"deviceArn": "arn:aws:braket:::device/quantum-simulator/amazon/sv1", "deviceName": "SV1",
                             "providerName": "Amazon Braket", "deviceType": "SIMULATOR", "deviceStatus": "ONLINE"}]}

    def get_device(self, deviceArn):  # noqa: N803
        return fixture("braket_device.json")

    def create_quantum_task(self, **kw):
        self.create_calls += 1
        if self.fail_create:
            raise self.fail_create
        tok = kw["clientToken"]
        if tok in self.by_token:
            return {"quantumTaskArn": self.by_token[tok], "status": "CREATED"}
        arn = f"arn:aws:braket:us-east-1:000000000000:quantum-task/{len(self.tasks) + 1:04d}"
        self.by_token[tok] = arn
        self.tasks[arn] = {"kw": kw, "status": "CREATED", "seq": list(self.status_sequence)}
        json.loads(kw["action"])  # must be valid JSON
        return {"quantumTaskArn": arn, "status": "CREATED"}

    def _advance(self, arn):
        t = self.tasks[arn]
        if t["status"] == "CANCELLED":
            return t
        if t["seq"]:
            t["status"] = t["seq"].pop(0)
        if t["status"] == "COMPLETED" and self.write_results:
            kw = t["kw"]
            key = f"{kw['outputS3KeyPrefix']}/{arn.rsplit('/', 1)[1]}/results.json"
            self.objects[(kw["outputS3Bucket"], key)] = json.dumps(self.result_doc).encode()
        return t

    def get_quantum_task(self, quantumTaskArn, additionalAttributeNames=None):  # noqa: N803
        if self.fail_status:
            raise self.fail_status
        t = self.tasks[quantumTaskArn]
        if additionalAttributeNames is not None:
            t = self._advance(quantumTaskArn)
        kw = t["kw"]
        out = {"quantumTaskArn": quantumTaskArn, "status": t["status"], "outputS3Bucket": kw["outputS3Bucket"],
               "outputS3Directory": f"{kw['outputS3KeyPrefix']}/{quantumTaskArn.rsplit('/', 1)[1]}"}
        if t["status"] == "QUEUED":
            out["queueInfo"] = {"queue": "QUANTUM_TASKS_QUEUE", "position": "3"}
        if t["status"] == "FAILED":
            out["failureReason"] = "Device calibration in progress"
        return out

    def cancel_quantum_task(self, quantumTaskArn, clientToken):  # noqa: N803
        self.cancel_calls += 1
        self.tasks[quantumTaskArn]["status"] = "CANCELLED"
        self.tasks[quantumTaskArn]["seq"] = []
        return {"cancellationStatus": "CANCELLING"}

    # --- s3
    def get_object(self, Bucket, Key):  # noqa: N803
        if (Bucket, Key) not in self.objects:
            raise ClientError("NoSuchKey", 404, "The specified key does not exist.")
        return {"Body": _Body(self.objects[(Bucket, Key)])}


def install() -> None:
    """Replace the real provider adapters in this process with fixture-backed fakes (tests only)."""
    from qstudio_quantum import providers
    providers.ADAPTERS["amazon_braket"] = providers.AmazonBraketAdapter(session_factory=FakeBraket().factory)
    providers.ADAPTERS["ibm_quantum"] = providers.IBMQuantumAdapter(http=FakeIBMHttp())
