"""Provider adapter contract tests (no network: recorded-shape fixtures and in-memory fakes)."""
from __future__ import annotations

import json

import pytest

from fixtures.provider_fakes import ClientError, FakeBraket, FakeIBMHttp, Resp, fixture, ibm_bitarray_result
from qstudio_quantum.providers import (AmazonBraketAdapter, IBMQuantumAdapter, ProviderError, ResultContractError,
                                       SubmitResult, provider_catalogue)
from qstudio_quantum.providers.contract import (RESULT_SCHEMA, distribution, hardware_result, measurement_map,
                                                validate_counts)
from qstudio_quantum.qsir import Circuit

IBM = {"api_key": "ibm-secret-key-123", "instance_crn": "crn:v1:bluemix:public:quantum-computing:us-east:a/x:y::"}
BRAKET = {"role_arn": "arn:aws:iam::111122223333:role/qstudio", "region": "us-east-1",
          "s3_bucket": "amazon-braket-fixture", "s3_prefix": "qs", "_connection_id": "conn-1"}


def bell(measure_swapped: bool = False) -> Circuit:
    c = Circuit(num_qubits=2, num_clbits=2)
    c.add("h", [0]); c.add("cx", [0, 1])
    if measure_swapped:
        c.add("measure", [1], clbits=[0]); c.add("measure", [0], clbits=[1])
    else:
        c.add("measure", [0], clbits=[0]); c.add("measure", [1], clbits=[1])
    return c


# ------------------------------------------------------------------ contract
def test_counts_validation_rejects_fabricated_shapes():
    assert validate_counts({"01": 3, "10": 1}) == {"01": 3, "10": 1}
    for bad in ({"01": 0.5}, {"01": 1, "1": 1}, {"0x": 1}, {}, {"01": -1}, {"01": True}):
        with pytest.raises(ResultContractError):
            validate_counts(bad)
    with pytest.raises(ResultContractError):
        validate_counts({"01": 1}, expected_bits=3)


def test_hardware_result_never_carries_state_data():
    r = hardware_result(provider_id="p", backend="b", provider_job_id="j", shots_requested=4, counts={"00": 3, "11": 1},
                        raw_status="DONE", mapping="m")
    assert r["schema"] == RESULT_SCHEMA and r["state_available"] is False
    assert r["statevector"] is None and r["density_matrix"] is None and r["probabilities"] is None
    assert r["shots_observed"] == 4 and r["bit_order"].startswith("classical bit 0")
    dist, src = distribution(r)
    assert src == "counts" and dist == {"00": 0.75, "11": 0.25}


def test_provider_probabilities_are_not_turned_into_counts():
    r = hardware_result(provider_id="p", backend="b", provider_job_id="j", shots_requested=0,
                        probabilities={"00": 0.5, "11": 0.5}, raw_status="DONE", mapping="m")
    assert r["counts"] is None and r["shots_observed"] is None
    assert distribution(r) == ({"00": 0.5, "11": 0.5}, "provider probabilities")
    with pytest.raises(ResultContractError):
        hardware_result(provider_id="p", backend="b", provider_job_id="j", shots_requested=0,
                        probabilities={"00": 0.7, "11": 0.7}, raw_status="DONE", mapping="m")


def test_measurement_map_refuses_ambiguous_circuits():
    assert measurement_map(bell()) == {0: 0, 1: 1}
    assert measurement_map(bell(True)) == {0: 1, 1: 0}
    dyn = Circuit(num_qubits=1, num_clbits=2)
    dyn.add("measure", [0], clbits=[0]); dyn.add("x", [0]); dyn.add("measure", [0], clbits=[1])
    assert measurement_map(dyn) is None


def test_catalogue_exposes_v11_capabilities():
    cat = {p["id"]: p for p in provider_catalogue()}
    for pid in ("ibm_quantum", "amazon_braket"):
        caps = cat[pid]["capabilities"]
        assert caps["result_retrieval"] is True and caps["calibration_data"] is True
        assert caps["cost_estimate_source"] == "rate_card" and caps["state_access"] is False
        assert cat[pid]["verified_live"] is False and cat[pid]["support"] == "adapter"
    assert cat["amazon_braket"]["capabilities"]["submission_idempotency"] == "provider_token"
    assert cat["azure_quantum"]["support"] == "unsupported"


# ----------------------------------------------------------------------- IBM
def test_ibm_discovery_details_and_calibration():
    http = FakeIBMHttp()
    a = IBMQuantumAdapter(http=http)
    backends = a.list_backends(IBM)
    assert [b["id"] for b in backends] == ["ibm_fixture_a", "ibm_fixture_b"]
    assert backends[0]["num_qubits"] == 127 and backends[1]["num_qubits"] is None   # unknown stays unknown
    d = a.describe_backend(IBM, "ibm_fixture_a")
    assert d["num_qubits"] == 127 and d["queue_length"] == 12 and "ecr" in d["native_gates"]
    cal = a.calibration(IBM, "ibm_fixture_a")
    assert cal["provider_timestamp"] == "2026-12-01T06:00:00Z" and cal["qubits"][0]["t1"] == 210.5
    assert cal["qubits"][1]["frequency"] is None                                    # not reported → None
    assert cal["summary"]["median_gate_error"]["sx"] == pytest.approx(0.0003)
    assert http.iam_calls == 1                                                      # bearer token cached


def test_ibm_status_mapping_never_reports_success():
    http = FakeIBMHttp()
    a = IBMQuantumAdapter(http=http)
    seen = [a.status(IBM, "d1fixturejob") for _ in range(3)]
    assert [s.status for s in seen] == ["submitted", "running", "collecting"]
    assert seen[0].metadata["queue_position"] == 4
    http.job_states = ["ibm_job_failed.json"]
    st = a.status(IBM, "d1fixturejob")
    assert st.status == "failed" and st.metadata["reason"] == "Circuit exceeds backend limits"


def test_ibm_results_from_samples_and_bitarray():
    http = FakeIBMHttp()
    http.job_states = ["ibm_job_completed.json"]
    a = IBMQuantumAdapter(http=http)
    ctx = {"backend": "ibm_fixture_a", "shots": 6, "num_clbits": 2}
    r = a.fetch_result(IBM, "d1fixturejob", ctx)
    assert r["counts"] == {"00": 2, "11": 3, "01": 1} and r["shots_observed"] == 6 and r["source"] == "hardware"
    # RuntimeEncoder BitArray: rows are big-endian bytes per shot → bitstring with clbit 0 right-most
    http.results = ibm_bitarray_result([[0b00], [0b11], [0b01], [0b11]], 2)
    r = a.fetch_result(IBM, "d1fixturejob", {**ctx, "shots": 4})
    assert r["counts"] == {"00": 1, "11": 2, "01": 1}
    http.results = {"unexpected": True}
    with pytest.raises(ResultContractError):
        a.fetch_result(IBM, "d1fixturejob", ctx)


def test_ibm_result_refused_before_completion():
    a = IBMQuantumAdapter(http=FakeIBMHttp())
    with pytest.raises(ProviderError) as e:
        a.fetch_result(IBM, "d1fixturejob", {"backend": "b", "shots": 1})
    assert e.value.code == "not_completed"


@pytest.mark.parametrize("status,code,retryable", [(401, "credentials_invalid", False), (403, "credentials_invalid", False),
                                                   (404, "provider_not_found", False), (429, "rate_limited", True),
                                                   (503, "provider_unavailable", True)])
def test_ibm_http_errors_are_mapped_without_secrets(status, code, retryable):
    http = FakeIBMHttp()
    http.overrides["/jobs/"] = Resp(status, {"errors": [{"message": "token bearer-token-xyz"}]})
    a = IBMQuantumAdapter(http=http)
    with pytest.raises(ProviderError) as e:
        a.status(IBM, "d1fixturejob")
    assert e.value.code == code and e.value.retryable is retryable
    assert "bearer-token-xyz" not in str(e.value) and IBM["api_key"] not in str(e.value)


def test_ibm_bad_api_key_and_cancel():
    a = IBMQuantumAdapter(http=FakeIBMHttp())
    with pytest.raises(ProviderError) as e:
        a.list_backends({**IBM, "api_key": "wrong-key"})
    assert e.value.code == "credentials_invalid" and "wrong-key" not in str(e.value)
    http = FakeIBMHttp()
    assert IBMQuantumAdapter(http=http).cancel(IBM, "d1fixturejob") is True and http.cancelled == ["d1fixturejob"]


def test_ibm_submit_requires_sdk_or_injected_runtime():
    a = IBMQuantumAdapter(http=FakeIBMHttp())
    with pytest.raises(ProviderError) as e:
        a.submit(IBM, "ibm_fixture_a", bell(), 100, {"idempotency_key": "x"})
    assert e.value.code == "sdk_missing"
    calls = []
    a = IBMQuantumAdapter(http=FakeIBMHttp(), runtime_submit=lambda *args: calls.append(args) or
                          SubmitResult("d1fixturejob", "Queued", "submitted"))
    assert a.submit(IBM, "ibm_fixture_a", bell(), 100, {}).provider_job_id == "d1fixturejob" and len(calls) == 1
    with pytest.raises(ProviderError):
        a.submit(IBM, "ibm_fixture_a", bell(), 0, {})


# -------------------------------------------------------------------- Braket
def test_braket_discovery_details_calibration():
    fake = FakeBraket()
    a = AmazonBraketAdapter(session_factory=fake.factory)
    names = {b["name"]: b for b in a.list_backends(BRAKET)}
    assert names["SV1"]["simulator"] is True and names["Aria 1"]["simulator"] is False
    d = a.describe_backend(BRAKET, fixture("braket_device.json")["deviceArn"])
    assert d["num_qubits"] == 25 and d["queue_length"] == "17" and d["max_shots"] == 5000
    cal = a.calibration(BRAKET, d["id"])
    assert cal["qubits"][0]["t1"] == 10.0 and cal["qubits"][1]["one_qubit_fidelity"] is None
    assert cal["summary"]["median_two_qubit_fidelity"] == 0.985
    assert a.validate_credentials(BRAKET)["external_id"] == "qstudio-conn-1"


def test_braket_submission_is_idempotent_per_job():
    fake = FakeBraket()
    a = AmazonBraketAdapter(session_factory=fake.factory)
    s1 = a.submit(BRAKET, "arn:dev", bell(), 8, {"idempotency_key": "job-1"})
    s2 = a.submit(BRAKET, "arn:dev", bell(), 8, {"idempotency_key": "job-1"})
    assert s1.provider_job_id == s2.provider_job_id and len(fake.tasks) == 1
    action = json.loads(fake.tasks[s1.provider_job_id]["kw"]["action"])
    assert "OPENQASM 3" in action["source"]
    with pytest.raises(ProviderError):
        a.submit({**BRAKET, "s3_bucket": "my-bucket"}, "arn:dev", bell(), 8, {"idempotency_key": "job-2"})


def test_braket_status_queue_and_results_remapped_to_classical_bits():
    fake = FakeBraket()
    a = AmazonBraketAdapter(session_factory=fake.factory)
    s = a.submit(BRAKET, "arn:dev", bell(True), 8, {"idempotency_key": "job-1"})
    st = a.status(BRAKET, s.provider_job_id)
    assert st.status == "submitted" and st.raw_status == "QUEUED" and st.metadata["queue_position"] == "3"
    assert a.status(BRAKET, s.provider_job_id).status == "running"
    assert a.status(BRAKET, s.provider_job_id).status == "collecting"
    # measured qubit order [q0, q1]; circuit writes q1 → c0 and q0 → c1
    r = a.fetch_result(BRAKET, s.provider_job_id, {"backend": "arn:dev", "shots": 8, "num_clbits": 2,
                                                   "measurement_map": {0: 1, 1: 0}})
    # shots [q0,q1]: 00,11,11,01,11,00,10,11 → c1c0 = q0q1 → "00","11","11","01","11","00","10","11"
    assert r["counts"] == {"00": 2, "11": 4, "01": 1, "10": 1} and "rebuilt" in r["mapping"]
    r2 = a.fetch_result(BRAKET, s.provider_job_id, {"backend": "arn:dev", "shots": 8})
    # without a map: measured-qubit order with lowest qubit right-most → q1q0
    assert r2["counts"] == {"00": 2, "11": 4, "10": 1, "01": 1}


def test_braket_probability_results_and_missing_results():
    fake = FakeBraket()
    fake.result_doc = fixture("braket_results_probabilities.json")
    a = AmazonBraketAdapter(session_factory=fake.factory)
    s = a.submit(BRAKET, "arn:aws:braket:::device/quantum-simulator/amazon/sv1", bell(), 8, {"idempotency_key": "j"})
    for _ in range(3):
        a.status(BRAKET, s.provider_job_id)
    r = a.fetch_result(BRAKET, s.provider_job_id, {"backend": "arn:aws:braket:::device/quantum-simulator/amazon/sv1", "shots": 8})
    assert r["counts"] is None and r["provider_probabilities"] == {"00": 0.5, "11": 0.5}
    assert r["source"] == "provider_simulator"
    fake2 = FakeBraket(); fake2.write_results = False
    a2 = AmazonBraketAdapter(session_factory=fake2.factory)
    s2 = a2.submit(BRAKET, "arn:dev", bell(), 8, {"idempotency_key": "k"})
    for _ in range(3):
        a2.status(BRAKET, s2.provider_job_id)
    with pytest.raises(ProviderError) as e:
        a2.fetch_result(BRAKET, s2.provider_job_id, {"backend": "arn:dev", "shots": 8})
    assert e.value.code == "provider_not_found"


@pytest.mark.parametrize("code,status,expected,retryable", [
    ("ThrottlingException", 400, "rate_limited", True), ("AccessDeniedException", 403, "credentials_invalid", False),
    ("ValidationException", 400, "provider_rejected", False), ("InternalServiceException", 500, "provider_unavailable", True)])
def test_braket_errors_are_mapped_and_redacted(code, status, expected, retryable):
    fake = FakeBraket()
    fake.fail_create = ClientError(code, status)
    a = AmazonBraketAdapter(session_factory=fake.factory)
    with pytest.raises(ProviderError) as e:
        a.submit(BRAKET, "arn:dev", bell(), 8, {"idempotency_key": "j"})
    assert e.value.code == expected and e.value.retryable is retryable
    assert "123456789012" not in str(e.value)   # provider message (may hold ARNs/keys) is never echoed


def test_braket_refuses_dynamic_circuits_and_zero_shots():
    a = AmazonBraketAdapter(session_factory=FakeBraket().factory)
    dyn = Circuit(num_qubits=1, num_clbits=2)
    dyn.add("measure", [0], clbits=[0]); dyn.add("x", [0]); dyn.add("measure", [0], clbits=[1])
    with pytest.raises(ProviderError) as e:
        a.submit(BRAKET, "arn:dev", dyn, 8, {"idempotency_key": "j"})
    assert e.value.code == "unsupported_program"
    with pytest.raises(ProviderError):
        a.submit(BRAKET, "arn:dev", bell(), 0, {"idempotency_key": "j"})
