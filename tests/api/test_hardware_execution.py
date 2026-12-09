"""End-to-end hardware execution (Milestones 0–1) with mocked providers.

The API runs as a real process; provider jobs are driven in-process with the real worker
functions and adapters whose transports are contract-fixture fakes. No live provider is called.
"""
from __future__ import annotations

import re

import pytest
import requests

from fixtures.provider_fakes import ClientError, FakeBraket, FakeIBMHttp, fixture
from qstudio_quantum import providers
from qstudio_quantum.providers import AmazonBraketAdapter, IBMQuantumAdapter, SubmitResult

pytestmark = pytest.mark.integration

BELL = {"num_qubits": 2, "num_clbits": 2, "operations": [
    {"id": "h", "gate": "h", "qubits": [0]}, {"id": "cx", "gate": "cx", "qubits": [0, 1]},
    {"id": "m0", "gate": "measure", "qubits": [0], "clbits": [0]}, {"id": "m1", "gate": "measure", "qubits": [1], "clbits": [1]}]}
DEVICE = "arn:aws:braket:us-east-1::device/qpu/fixture/Aria-1"


# ------------------------------------------------------------------ fixtures
def _upgrade(stack, user, plan="researcher"):
    from qstudio_api.db.pgwire import Connection
    org = user.ok("GET", "/organisations")["organisations"][0]["id"]
    c = Connection(stack["dsn"]("owner"))
    c.execute("UPDATE subscriptions SET status = 'canceled' WHERE organisation_id = $1", [org])
    c.execute("""INSERT INTO subscriptions (organisation_id, plan_id, status, payment_provider)
                 VALUES ($1,$2,'active','invoice')""", [org, plan])
    c.close()


@pytest.fixture
def hw(stack, client, monkeypatch):
    from qstudio_api.config import Settings
    from qstudio_api.db import Database
    user = client("Hardware Researcher")
    _upgrade(stack, user)
    project = user.ok("POST", "/projects", json={"workspace_id": user.workspace, "name": "HW"})["project"]
    conn = user.ok("POST", f"/workspaces/{user.workspace}/provider-connections", json={
        "provider_id": "amazon_braket", "label": "braket",
        "fields": {"role_arn": "arn:aws:iam::111122223333:role/qstudio", "region": "us-east-1",
                   "s3_bucket": "amazon-braket-fixture", "s3_prefix": "qs",
                   "aws_access_key_id": "AKIAFIXTURE000000", "aws_secret_access_key": "fixture-secret-access-key-zz"}})
    fake = FakeBraket()
    monkeypatch.setitem(providers.ADAPTERS, "amazon_braket", AmazonBraketAdapter(session_factory=fake.factory))
    db = Database(stack["dsn"]("worker"))
    yield {"user": user, "project": project, "conn": conn["id"], "fake": fake, "db": db, "settings": Settings(),
           "stack": stack}
    db.close()


def _submit(h, **extra):
    body = {"kind": "circuit", "qsir": BELL, "provider_id": "amazon_braket", "backend": DEVICE, "shots": 8,
            "credential_id": h["conn"], "confirm_hardware": True, **extra}
    return h["user"].req("POST", f"/projects/{h['project']['id']}/jobs", json=body)


def _due(h, job_id):
    with h["db"].tx() as t:
        t.execute("UPDATE execution_jobs SET next_poll_at = now() WHERE id = $1::uuid", job_id)


def _start(h, job_id):
    from qstudio_worker.main import claim, process_provider
    job = claim(h["db"], roles=("provider",), job_id=job_id)
    assert job is not None
    process_provider(h["db"], h["settings"], job)


def _poll(h, job_id, n=1):
    from qstudio_worker.main import poll_provider_jobs
    for _ in range(n):
        _due(h, job_id)
        poll_provider_jobs(h["db"], h["settings"], job_id=job_id)


def _job(h, job_id):
    return h["user"].ok("GET", f"/jobs/{job_id}")["job"]


# --------------------------------------------------------------------- tests
def test_braket_success_lifecycle_and_timeline(hw):
    r = _submit(hw)
    assert r.status_code == 200, r.text
    body = r.json()
    jid = body["job"]["id"]
    assert body["job"]["status"] == "queued" and body["estimate"]["basis"] == "unavailable"
    assert body["estimate"]["amount"] is None                      # never invented
    _start(hw, jid)
    j = _job(hw, jid)
    assert j["status"] == "submitted" and j["provider_job_id"].startswith("arn:aws:braket")
    assert j["result_state"] == "pending" and hw["fake"].create_calls == 1
    task_kw = hw["fake"].tasks[j["provider_job_id"]]["kw"]
    assert task_kw["clientToken"] == jid and task_kw["shots"] == 8
    # the worker assumes the customer's role with this connection's ExternalId
    assert hw["fake"].seen_creds[-1]["_connection_id"] == hw["conn"]
    assert AmazonBraketAdapter.external_id(hw["fake"].seen_creds[-1]) == f"qstudio-{hw['conn']}"
    _poll(hw, jid)                                                  # QUEUED
    j = _job(hw, jid)
    assert j["status"] == "submitted" and j["raw_status"] == "QUEUED"   # provider queue ≠ Q-Studio 'queued'
    _poll(hw, jid)                                                  # RUNNING
    assert _job(hw, jid)["status"] == "running"
    _poll(hw, jid)                                                  # COMPLETED → collect
    j = _job(hw, jid)
    assert j["status"] == "succeeded" and j["result_state"] == "collected" and j["raw_status"] == "COMPLETED"
    types = [e["event_type"] for e in j["events"]]
    for t in ("backend_selected", "estimate_created", "submitted", "provider_submitted", "provider_progress",
              "result_collection_started", "result_collected", "succeeded"):
        assert t in types, (t, types)
    res = hw["user"].ok("GET", f"/jobs/{jid}/result")["result"]["result"]
    assert res["schema"] == "qstudio.result/1" and res["source"] == "hardware"
    assert res["counts"] == {"00": 2, "11": 4, "10": 1, "01": 1} and res["shots_observed"] == 8
    assert res["statevector"] is None and res["state_available"] is False and res["probabilities"] is None
    assert j["collection_attempts"][0]["outcome"] == "succeeded"
    # nothing claims or submits it again
    from qstudio_worker.main import claim
    assert claim(hw["db"], roles=("provider",), job_id=jid) is None
    assert hw["fake"].create_calls == 1


def test_submission_happens_once_even_if_processed_twice(hw):
    from qstudio_worker.main import process_provider
    jid = _submit(hw).json()["job"]["id"]
    _start(hw, jid)
    with hw["db"].tx() as t:
        row = t.fetchone("SELECT * FROM execution_jobs WHERE id = $1::uuid", jid)
    process_provider(hw["db"], hw["settings"], dict(row, status="provisioning"))
    assert hw["fake"].create_calls == 1


def test_provider_rejection_is_terminal_and_not_retried(hw):
    hw["fake"].fail_create = ClientError("ValidationException")
    jid = _submit(hw).json()["job"]["id"]
    _start(hw, jid)
    j = _job(hw, jid)
    assert j["status"] == "failed" and j["error_code"] == "provider_rejected" and j["provider_job_id"] is None
    assert "123456789012" not in j["error_message"]
    assert any(e["event_type"] == "submission_rejected" for e in j["events"])
    _poll(hw, jid, 2)
    assert hw["fake"].create_calls == 1


def test_rate_limited_status_defers_without_failing(hw):
    jid = _submit(hw).json()["job"]["id"]
    _start(hw, jid)
    hw["fake"].fail_status = ClientError("ThrottlingException", 429)
    _poll(hw, jid)
    j = _job(hw, jid)
    assert j["status"] == "submitted" and any("deferred" in (e["message"] or "") for e in j["events"])
    hw["fake"].fail_status = None
    _poll(hw, jid, 3)
    assert _job(hw, jid)["status"] == "succeeded"


def test_provider_failure_reports_reason(hw):
    hw["fake"].status_sequence = ["QUEUED", "FAILED"]
    jid = _submit(hw).json()["job"]["id"]
    _start(hw, jid)
    _poll(hw, jid, 2)
    j = _job(hw, jid)
    assert j["status"] == "failed" and j["error_code"] == "provider_failed"
    assert "calibration" in j["error_message"] and j["raw_status"] == "FAILED"


def test_result_retrieval_failure_is_visible_and_retriable_without_resubmission(hw):
    fake = hw["fake"]
    fake.write_results = False
    jid = _submit(hw).json()["job"]["id"]
    _start(hw, jid)
    _poll(hw, jid, 3)
    j = _job(hw, jid)
    assert j["status"] == "unknown" and j["error_code"] == "result_retrieval_failed"
    assert j["result_state"] == "retrieval_failed" and j["raw_status"] == "COMPLETED"   # raw status retained
    assert j["can_retry_collection"] is True and j["provider_job_id"]
    assert hw["user"].req("GET", f"/jobs/{jid}/result").status_code == 404
    assert any(e["event_type"] == "result_retrieval_failed" for e in j["events"])
    # explicit retry; a concurrent/duplicate request is refused
    assert hw["user"].ok("POST", f"/jobs/{jid}/collect")["job"]["status"] == "collecting"
    dup = hw["user"].req("POST", f"/jobs/{jid}/collect")
    assert dup.status_code == 409
    # provider makes results available; the retry collects them
    task = fake.tasks[j["provider_job_id"]]
    key = f"{task['kw']['outputS3KeyPrefix']}/{j['provider_job_id'].rsplit('/', 1)[1]}/results.json"
    import json as _json
    fake.objects[(task["kw"]["outputS3Bucket"], key)] = _json.dumps(fixture("braket_results_measurements.json")).encode()
    _poll(hw, jid)
    j = _job(hw, jid)
    assert j["status"] == "succeeded" and j["result_state"] == "collected"
    assert fake.create_calls == 1                                                      # never resubmitted
    attempts = j["collection_attempts"]
    assert attempts[0]["outcome"] == "failed" and attempts[-1]["outcome"] == "succeeded"
    assert attempts[-1]["trigger_kind"] == "user_retry"
    assert hw["user"].req("POST", f"/jobs/{jid}/collect").status_code == 409            # nothing left to retry


def test_duplicate_collection_is_prevented_by_the_database(hw):
    from qstudio_api.db.pgwire import Connection
    jid = _submit(hw).json()["job"]["id"]
    c = Connection(hw["stack"]["dsn"]("worker"))
    ws = hw["user"].workspace
    c.execute("""INSERT INTO result_collection_attempts (job_id, workspace_id, attempt, trigger_kind)
                 VALUES ($1,$2,1,'automatic')""", [jid, ws])
    with pytest.raises(Exception):
        c.execute("""INSERT INTO result_collection_attempts (job_id, workspace_id, attempt, trigger_kind)
                     VALUES ($1,$2,2,'automatic')""", [jid, ws])
    c.close()


def test_cancellation_is_sent_to_the_provider(hw):
    jid = _submit(hw).json()["job"]["id"]
    _start(hw, jid)
    hw["user"].ok("POST", f"/jobs/{jid}/cancel")
    _poll(hw, jid)
    j = _job(hw, jid)
    assert j["status"] == "cancelled" and hw["fake"].cancel_calls == 1
    assert "billed by the provider" in j["error_message"]


def test_cancel_before_submission_sends_nothing(hw):
    jid = _submit(hw).json()["job"]["id"]
    hw["user"].ok("POST", f"/jobs/{jid}/cancel")
    assert _job(hw, jid)["status"] == "cancelled" and hw["fake"].create_calls == 0


def test_stale_worker_during_submission_becomes_unknown(hw):
    from qstudio_worker.main import recover_stale
    jid = _submit(hw).json()["job"]["id"]
    with hw["db"].tx() as t:
        t.execute("""UPDATE execution_jobs SET status = 'compiling', submission_started_at = now(),
                     heartbeat_at = now() - interval '10 minutes' WHERE id = $1::uuid""", jid)
    recover_stale(hw["db"], stale_seconds=1)
    j = _job(hw, jid)
    assert j["status"] == "unknown" and j["error_code"] == "submission_state_unknown"
    # and a stale job that never started submission fails explicitly
    jid2 = _submit(hw).json()["job"]["id"]
    with hw["db"].tx() as t:
        t.execute("""UPDATE execution_jobs SET status = 'provisioning', heartbeat_at = now() - interval '10 minutes'
                     WHERE id = $1::uuid""", jid2)
    recover_stale(hw["db"], stale_seconds=1)
    assert _job(hw, jid2)["error_code"] == "worker_lost"
    assert hw["fake"].create_calls == 0


def test_provenance_is_immutable_after_submission(hw):
    jid = _submit(hw).json()["job"]["id"]
    _start(hw, jid)
    for stmt in ("UPDATE execution_jobs SET shots = 9 WHERE id = $1::uuid",
                 "UPDATE execution_jobs SET circuit_hash = 'sha256:x' WHERE id = $1::uuid",
                 "UPDATE execution_jobs SET provider_job_id = 'other' WHERE id = $1::uuid",
                 "UPDATE execution_jobs SET spec = spec || '{\"shots\": 1}' WHERE id = $1::uuid"):
        with pytest.raises(Exception, match="immutable|write-once"):
            with hw["db"].tx() as t:
                t.execute(stmt, jid)


def test_hardware_rerun_requires_fresh_confirmation(hw):
    jid = _submit(hw).json()["job"]["id"]
    r = hw["user"].req("POST", f"/jobs/{jid}/rerun")
    assert r.status_code == 409 and r.json()["error"]["code"] == "confirmation_required"
    assert hw["user"].ok("POST", f"/jobs/{jid}/rerun", json={"confirm_hardware": True})["job"]["parent_job_id"] == jid


def test_hardware_preflight_rejections(hw):
    no_measure = {"num_qubits": 1, "num_clbits": 0, "operations": [{"id": "h", "gate": "h", "qubits": [0]}]}
    assert _submit(hw, qsir=no_measure).json()["error"]["code"] == "no_measurements"
    assert _submit(hw, noise={"depolarizing": 0.01}).json()["error"]["code"] == "invalid_noise"
    assert _submit(hw, confirm_hardware=False).json()["error"]["code"] == "confirmation_required"
    r = hw["user"].req("POST", f"/projects/{hw['project']['id']}/jobs", json={
        "kind": "native", "source": "print(1)", "provider_id": "amazon_braket", "backend": DEVICE,
        "credential_id": hw["conn"], "confirm_hardware": True})
    assert r.json()["error"]["code"] == "hardware_requires_circuit"


def test_rate_cards_estimates_and_budget_enforcement(hw):
    u, ws, pid = hw["user"], hw["user"].workspace, hw["project"]["id"]
    bad = u.req("POST", f"/workspaces/{ws}/rate-cards", json={"provider_id": "amazon_braket", "currency": "USD",
                                                             "per_task": "0.3", "source_url": "http://x", "effective_from": "2026-01-01"})
    assert bad.status_code == 422                                    # https source required
    u.ok("POST", f"/workspaces/{ws}/rate-cards", json={
        "provider_id": "amazon_braket", "backend_pattern": DEVICE, "currency": "USD", "per_task": "0.30",
        "per_shot": "0.03", "source_url": "https://aws.amazon.com/braket/pricing/", "effective_from": "2026-01-01",
        "note": "fixture prices"})
    pre = u.ok("POST", f"/projects/{pid}/hardware/estimate", json={"provider_id": "amazon_braket", "backend": DEVICE,
                                                                 "shots": 100, "credential_id": hw["conn"]})
    assert pre["estimate"]["basis"] == "rate_card" and float(pre["estimate"]["amount"]) == pytest.approx(3.30)
    assert "bills you directly" in pre["estimate"]["disclaimer"]
    u.ok("POST", f"/workspaces/{ws}/budgets", json={"name": "Project cap", "project_id": pid, "amount_limit": "1.00",
                                                   "currency": "USD"})
    ok = _submit(hw, shots=10)                                       # 0.30 + 10 × 0.03 = 0.60
    assert ok.status_code == 200 and float(ok.json()["estimate"]["amount"]) == pytest.approx(0.60)
    over = _submit(hw, shots=10)                                     # 0.60 committed + 0.60 > 1.00
    assert over.status_code == 402 and over.json()["error"]["code"] == "budget_exceeded"
    rejected = _job(hw, over.json()["error"]["details"]["job_id"])
    assert rejected["status"] == "failed" and rejected["error_code"] == "budget_exceeded"
    assert any(e["event_type"] == "budget_rejected" for e in rejected["events"])
    assert hw["fake"].create_calls == 0
    budgets = u.ok("GET", f"/workspaces/{ws}/budgets")["budgets"]
    assert float(budgets[0]["committed_estimate"]) == pytest.approx(0.60)   # the rejected job does not count
    # a backend without any estimate is blocked by a budget unless explicitly allowed
    other = _submit(hw, backend="arn:aws:braket:us-east-1::device/qpu/fixture/Other", shots=5)
    assert other.status_code == 402 and other.json()["error"]["code"] == "budget_estimate_unavailable"
    # budget rejection reached the audit log
    from qstudio_api.db.pgwire import Connection
    c = Connection(hw["stack"]["dsn"]("owner"))
    _, rows, _ = c.execute("SELECT outcome FROM audit_logs WHERE action = 'job.budget_rejected' AND target_id = $1",
                           [over.json()["error"]["details"]["job_id"]])
    c.close()
    assert rows and rows[0][0] == "denied"


def test_budget_rbac_and_tenant_isolation(hw, client):
    outsider = client("Outsider")
    r = outsider.req("POST", f"/workspaces/{hw['user'].workspace}/budgets",
                     json={"name": "x", "amount_limit": "5", "currency": "USD"})
    assert r.status_code in (403, 404)
    assert outsider.req("GET", f"/workspaces/{hw['user'].workspace}/rate-cards").status_code in (403, 404)
    assert outsider.req("POST", f"/provider-connections/{hw['conn']}/backends/refresh").status_code == 404


def test_backend_discovery_and_calibration_snapshots(hw):
    u, cid = hw["user"], hw["conn"]
    assert u.ok("GET", f"/provider-connections/{cid}/backends")["backends"] == []
    live = u.ok("POST", f"/provider-connections/{cid}/backends/refresh")
    assert {b["name"] for b in live["backends"]} == {"Aria 1", "SV1"}
    cached = u.ok("GET", f"/provider-connections/{cid}/backends")
    assert len(cached["backends"]) == 2 and cached["stale"] is False
    u.ok("POST", f"/provider-connections/{cid}/backend/refresh", json={"backend": DEVICE, "kind": "details"})
    cal = u.ok("POST", f"/provider-connections/{cid}/backend/refresh", json={"backend": DEVICE, "kind": "calibration"})
    assert cal["data"]["qubits"][0]["t1"] == 10.0
    detail = u.ok("GET", f"/provider-connections/{cid}/backend", params={"backend": DEVICE})
    assert detail["details"]["data"]["num_qubits"] == 25 and detail["calibration"]["data"]["summary"]["median_two_qubit_fidelity"] == 0.985
    assert len(detail["calibration_history"]) == 1
    conns = u.ok("GET", f"/workspaces/{u.workspace}/provider-connections")["connections"]
    assert conns[0]["external_id"] == f"qstudio-{cid}"


def test_comparison_report_validity_rules(hw):
    u, pid = hw["user"], hw["project"]["id"]
    hj = _submit(hw).json()["job"]["id"]
    _start(hw, hj)
    _poll(hw, hj, 3)
    ideal = u.wait_job(u.ok("POST", f"/projects/{pid}/jobs", json={"kind": "circuit", "qsir": BELL, "shots": 1000,
                                                                  "seed": 7})["job"]["id"])
    other = dict(BELL, operations=BELL["operations"][:1] + BELL["operations"][2:])
    diff = u.wait_job(u.ok("POST", f"/projects/{pid}/jobs", json={"kind": "circuit", "qsir": other, "shots": 100})["job"]["id"])
    rep = u.ok("GET", "/compare", params={"jobs": f"{hj},{ideal['id']},{diff['id']}"})
    cls = {j["job_id"]: j["run_class"] for j in rep["jobs"]}
    assert cls[hj] == "hardware_raw" and cls[ideal["id"]] == "ideal_simulation"
    pair = next(p for p in rep["pairs"] if {p["a"], p["b"]} == {hj, ideal["id"]})
    assert pair["valid"] and 0 <= pair["total_variation_distance"] <= 1 and pair["hellinger_distance"] is not None
    bad = next(p for p in rep["pairs"] if {p["a"], p["b"]} == {hj, diff["id"]})
    assert not bad["valid"] and bad["total_variation_distance"] is None and "Different circuits" in bad["reason"]
    assert "Hardware (mitigated)" in rep["not_included"]


def test_secrets_never_leak_through_jobs_exports_or_logs(hw):
    jid = _submit(hw).json()["job"]["id"]
    _start(hw, jid)
    _poll(hw, jid, 3)
    u = hw["user"]
    blobs = [u.req("GET", f"/jobs/{jid}").text, u.req("GET", f"/jobs/{jid}/export", params={"format": "json"}).text,
             u.req("GET", f"/jobs/{jid}/logs").text, u.req("GET", f"/workspaces/{u.workspace}/provider-connections").text,
             u.req("GET", f"/provider-connections/{hw['conn']}/backends").text]
    for b in blobs:
        assert "fixture-secret-access-key-zz" not in b and "AKIAFIXTURE000000" not in b


def test_ibm_flow_with_injected_runtime(hw, monkeypatch, stack):
    """IBM: REST status/results through the fixture transport; ISA submission stubbed (qiskit not installed)."""
    http = FakeIBMHttp()
    adapter = IBMQuantumAdapter(http=http, runtime_submit=lambda *a: SubmitResult("d1fixturejob", "Queued", "submitted"))
    monkeypatch.setitem(providers.ADAPTERS, "ibm_quantum", adapter)
    u = hw["user"]
    conn = u.ok("POST", f"/workspaces/{u.workspace}/provider-connections", json={
        "provider_id": "ibm_quantum", "label": "ibm", "fields": {"api_key": "ibm-secret-key-123", "instance_crn": "crn:v1:x"}})
    jid = u.ok("POST", f"/projects/{hw['project']['id']}/jobs", json={
        "kind": "circuit", "qsir": BELL, "provider_id": "ibm_quantum", "backend": "ibm_fixture_a", "shots": 6,
        "credential_id": conn["id"], "confirm_hardware": True})["job"]["id"]
    _start(hw, jid)
    _poll(hw, jid, 3)
    j = _job(hw, jid)
    assert j["status"] == "succeeded", j
    res = u.ok("GET", f"/jobs/{jid}/result")["result"]["result"]
    assert res["counts"] == {"00": 2, "11": 3, "01": 1} and res["provider_id"] == "ibm_quantum"
    assert "ibm-secret-key-123" not in u.req("GET", f"/jobs/{jid}").text
    _ = (re, requests, stack)


def test_worker_exception_during_submission_never_claims_failure(hw):
    """If the worker crashes after the submission marker, the job is 'unknown' (may exist at the provider)."""
    from qstudio_worker.main import fail_unhandled_job
    jid = _submit(hw).json()["job"]["id"]
    with hw["db"].tx() as t:
        t.execute("""UPDATE execution_jobs SET status = 'compiling', submission_started_at = now() WHERE id = $1::uuid""", jid)
        row = t.fetchone("SELECT * FROM execution_jobs WHERE id = $1::uuid", jid)
    fail_unhandled_job(hw["db"], row, "execution", RuntimeError("boom"))
    j = _job(hw, jid)
    assert j["status"] == "unknown" and j["error_code"] == "submission_state_unknown"
    # once a provider job id exists, a worker exception leaves monitoring in place
    jid2 = _submit(hw).json()["job"]["id"]
    _start(hw, jid2)
    with hw["db"].tx() as t:
        row = t.fetchone("SELECT * FROM execution_jobs WHERE id = $1::uuid", jid2)
    fail_unhandled_job(hw["db"], row, "execution", RuntimeError("boom"))
    assert _job(hw, jid2)["status"] == "submitted"


def test_migrations_verify_with_new_tenant_tables(stack, capsys):
    from qstudio_api.db import migrate
    assert migrate.verify(stack["dsn"]("owner")) is True
    out = capsys.readouterr().out
    assert "FAIL" not in out
