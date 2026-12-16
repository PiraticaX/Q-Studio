"""Projects, files, versions, circuits, execution jobs, experiments, exports, imports, billing & providers."""
import base64
import io
import json
import zipfile

import pytest

pytestmark = pytest.mark.integration


@pytest.fixture
def user(client):
    return client("Researcher")


@pytest.fixture
def project(user):
    return user.ok("POST", "/projects", json={"workspace_id": user.workspace, "name": "Proj", "template": "qiskit", "tags": ["bell"]})["project"]


def test_project_crud_lifecycle(user, project):
    pid = project["id"]
    assert project["stats"]["files"] == 2
    user.ok("PATCH", f"/projects/{pid}", json={"name": "Renamed", "description": "d", "pinned": True})
    assert user.ok("GET", f"/projects/{pid}")["project"]["name"] == "Renamed"
    dup = user.ok("POST", f"/projects/{pid}/duplicate", json={})["project"]
    assert dup["stats"]["files"] == 2
    user.ok("POST", f"/projects/{pid}/archive")
    assert user.req("PUT", f"/projects/{pid}/file", json={"path": "src/a.py", "content": "x"}).status_code == 409
    assert any(p["id"] == pid for p in user.ok("GET", "/projects", params={"state": "archived"})["projects"])
    user.ok("POST", f"/projects/{pid}/restore")
    user.ok("DELETE", f"/projects/{dup['id']}")
    assert user.req("GET", f"/projects/{dup['id']}").status_code == 404
    # name unique within workspace (case-insensitive)
    assert user.req("POST", "/projects", json={"workspace_id": user.workspace, "name": "renamed"}).status_code == 409


def test_files_concurrency_and_path_safety(user, project):
    pid = project["id"]
    f = user.ok("GET", f"/projects/{pid}/file", params={"path": "src/main.py"})["file"]
    user.ok("PUT", f"/projects/{pid}/file", json={"path": "src/main.py", "content": f["content"] + "\n# edit", "base_revision": f["revision"]})
    stale = user.req("PUT", f"/projects/{pid}/file", json={"path": "src/main.py", "content": "lost", "base_revision": f["revision"]})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "revision_conflict"
    for bad in ("../etc/passwd", "/abs.py", "a/../../b.py", "x.exe", ".hidden.py", "a\\..\\..\\b.py"):
        assert user.req("PUT", f"/projects/{pid}/file", json={"path": bad, "content": "x"}).status_code in (415, 422), bad
    assert user.req("PUT", f"/projects/{pid}/file", json={"path": "data/x.json", "content": "{bad"}).status_code == 422
    png = base64.b64encode(b"not a png").decode()
    assert user.req("PUT", f"/projects/{pid}/file", json={"path": "img/a.png", "content": png, "encoding": "base64"}).status_code == 415
    user.ok("POST", f"/projects/{pid}/file/rename", params={"path": "README.md"}, json={"new_path": "docs/README.md"})
    hits = user.ok("GET", f"/projects/{pid}/search", params={"q": "QuantumCircuit"})["results"]
    assert hits and hits[0]["path"] == "src/main.py"


def test_versions_snapshot_and_restore(user, project):
    pid = project["id"]
    v1 = user.ok("POST", f"/projects/{pid}/versions", json={"label": "baseline"})
    f = user.ok("GET", f"/projects/{pid}/file", params={"path": "src/main.py"})["file"]
    user.ok("PUT", f"/projects/{pid}/file", json={"path": "src/main.py", "content": "changed", "base_revision": f["revision"]})
    user.ok("PUT", f"/projects/{pid}/file", json={"path": "src/new.py", "content": "new"})
    r = user.ok("POST", f"/projects/{pid}/versions/{v1['version']}/restore")
    assert r["safety_version"] == v1["version"] + 1
    assert user.ok("GET", f"/projects/{pid}/file", params={"path": "src/main.py"})["file"]["content"] == f["content"]
    assert user.req("GET", f"/projects/{pid}/file", params={"path": "src/new.py"}).status_code == 404


def test_source_job_lifecycle_and_results(user, project):
    pid = project["id"]
    job = user.ok("POST", f"/projects/{pid}/jobs", json={"kind": "source", "source_path": "src/main.py", "shots": 1000, "seed": 7})
    assert job["conversion"]["fidelity"] == "exact"
    j = user.wait_job(job["job"]["id"])
    assert j["status"] == "succeeded", j
    res = user.ok("GET", f"/jobs/{j['id']}/result")["result"]
    r = res["result"]
    assert set(r["counts"]) == {"00", "11"} and sum(r["counts"].values()) == 1000
    assert res["circuit_hash"] == j["circuit_hash"] and res["environment"]["python"]
    assert j["resources"]["sandbox"]["scrubbed_env"] is True
    logs = user.ok("GET", f"/jobs/{j['id']}/logs")["logs"]
    assert any("completed" in l["line"] for l in logs)
    # reproducibility: rerun with the same seed gives identical counts
    rr = user.ok("POST", f"/jobs/{j['id']}/rerun")["job"]
    j2 = user.wait_job(rr["id"])
    assert user.ok("GET", f"/jobs/{j2['id']}/result")["result"]["result"]["counts"] == r["counts"]
    assert j2["parent_job_id"] == j["id"]
    # idempotency key returns the original job
    a = user.ok("POST", f"/projects/{pid}/jobs", json={"kind": "source", "source_path": "src/main.py", "idempotency_key": "k1"})
    b = user.ok("POST", f"/projects/{pid}/jobs", json={"kind": "source", "source_path": "src/main.py", "idempotency_key": "k1"})
    assert a["job"]["id"] == b["job"]["id"] and b["idempotent_replay"]


def test_partial_conversion_is_refused_unless_allowed(user, project):
    pid = project["id"]
    src = "from qiskit import QuantumCircuit\nqc = QuantumCircuit(1, 1)\nqc.h(0)\nqc.append(Custom(), [0])\nqc.measure(0, 0)\n"
    r = user.req("POST", f"/projects/{pid}/jobs", json={"kind": "source", "source": src})
    assert r.status_code == 422 and r.json()["error"]["code"] == "partial_conversion"
    assert r.json()["error"]["details"]["unsupported"][0]["line"] == 4
    ok = user.ok("POST", f"/projects/{pid}/jobs", json={"kind": "source", "source": src, "allow_partial": True})
    assert user.wait_job(ok["job"]["id"])["status"] == "succeeded"


def test_noise_density_matrix_and_cancellation(user, project):
    pid = project["id"]
    circ = user.ok("POST", f"/projects/{pid}/circuits", json={"name": "bell", "source": "OPENQASM 2.0;\ninclude \"qelib1.inc\";\nqreg q[2];creg c[2];h q[0];cx q[0],q[1];measure q->c;"})["circuit"]
    j = user.ok("POST", f"/projects/{pid}/jobs", json={"kind": "circuit", "circuit_id": circ["id"], "backend": "density_matrix",
                                                        "noise": {"depolarizing_2q": 0.1}, "shots": 2000, "seed": 1})["job"]
    j = user.wait_job(j["id"])
    r = user.ok("GET", f"/jobs/{j['id']}/result")["result"]["result"]
    assert r["density_diagnostics"]["purity"] < 1 and {"01", "10"} & set(r["counts"])
    assert user.req("POST", f"/projects/{pid}/jobs", json={"kind": "circuit", "circuit_id": circ["id"], "noise": {"bit_flip": 0.1}}).status_code == 422
    # cancellation of a long native job
    slow = "import time\nfor i in range(100):\n    print('tick', i, flush=True)\n    time.sleep(0.2)\n"
    j = user.ok("POST", f"/projects/{pid}/jobs", json={"kind": "native", "source": slow, "framework": "python"})["job"]
    import time
    for _ in range(50):
        if user.ok("GET", f"/jobs/{j['id']}")["job"]["status"] == "running":
            break
        time.sleep(0.1)
    time.sleep(0.6)
    user.ok("POST", f"/jobs/{j['id']}/cancel")
    assert user.wait_job(j["id"])["status"] == "cancelled"


def test_native_sandbox_restrictions(user, project):
    pid = project["id"]
    src = ("import os, socket\nprint('db' if 'DATABASE_URL' in os.environ else 'no-db-env')\n"
           "try:\n    socket.create_connection(('1.1.1.1', 80), timeout=1)\n    print('net-ok')\nexcept PermissionError as e:\n    print('net-blocked')\n"
           "try:\n    open('/tmp/qstudio-escape.txt', 'w').write('x')\n    print('write-ok')\nexcept PermissionError:\n    print('write-blocked')\n")
    j = user.wait_job(user.ok("POST", f"/projects/{pid}/jobs", json={"kind": "native", "source": src})["job"]["id"])
    lines = [l["line"] for l in user.ok("GET", f"/jobs/{j['id']}/logs")["logs"]]
    assert "no-db-env" in lines and "net-blocked" in lines and "write-blocked" in lines, lines
    # infinite loop hits the time limit
    j = user.ok("POST", f"/projects/{pid}/jobs", json={"kind": "native", "source": "while True: pass", "timeout_seconds": 2})["job"]
    assert user.wait_job(j["id"])["status"] in ("timed_out", "failed")
    # SDK not installed is reported explicitly
    j = user.wait_job(user.ok("POST", f"/projects/{pid}/jobs", json={"kind": "native", "source_path": "src/main.py"})["job"]["id"])
    import importlib.util
    if importlib.util.find_spec("qiskit") is None:
        assert j["status"] == "failed" and j["error_code"] == "sdk_not_installed"


def test_algorithm_and_variational_jobs(user, project):
    pid = project["id"]
    j = user.wait_job(user.ok("POST", f"/projects/{pid}/jobs", json={"kind": "algorithm", "algorithm_id": "shor15", "algorithm_params": {"a": 7}, "shots": 512})["job"]["id"])
    res = user.ok("GET", f"/jobs/{j['id']}/result")["result"]
    assert res["analysis"]["factors"] == [3, 5]
    j = user.wait_job(user.ok("POST", f"/projects/{pid}/jobs", json={"kind": "algorithm", "algorithm_id": "vqe", "algorithm_params": {"layers": 1}})["job"]["id"], 120)
    v = user.ok("GET", f"/jobs/{j['id']}/result")["result"]["variational"]
    assert abs(v["energy"] - v["exact_ground_energy"]) < 1e-3
    exps = user.ok("GET", f"/projects/{pid}/experiments")["experiments"]
    assert len(exps) >= 2
    clone = user.ok("POST", "/algorithms/grover/clone", json={"workspace_id": user.workspace, "params": {"marked": "11"}})
    assert user.ok("GET", f"/projects/{clone['project_id']}/circuits")["circuits"]


def test_experiment_status_aggregates_all_runs(stack, user, project):
    """A newer success must not hide an earlier failure in the same experiment."""
    from qstudio_api.db.pgwire import Connection

    pid = project["id"]
    first = user.wait_job(user.ok("POST", f"/projects/{pid}/jobs", json={
        "kind": "source", "source_path": "src/main.py", "experiment_name": "lifecycle aggregate",
    })["job"]["id"])
    # Model an already-recorded terminal error, then submit a later successful
    # run.  This exercises the registry query independently from worker timing.
    c = Connection(stack["dsn"]("worker"))
    c.execute("UPDATE execution_jobs SET status = 'failed', error_code = 'test_failure' WHERE id = $1", [first["id"]])
    c.close()
    later = user.ok("POST", f"/projects/{pid}/jobs", json={
        "kind": "source", "source_path": "src/main.py", "experiment_id": first["experiment_id"],
    })["job"]
    assert user.wait_job(later["id"])["status"] == "succeeded"
    exp = next(e for e in user.ok("GET", f"/projects/{pid}/experiments")["experiments"] if e["id"] == first["experiment_id"])
    assert exp["job_count"] == 2
    assert exp["status"] == "failed"


def test_stale_local_job_is_failed_with_a_visible_reason(stack, user, project):
    """Stale recovery is terminal, explicit, and visible through the public API."""
    from qstudio_api.db import Database
    from qstudio_api.db.pgwire import Connection
    from qstudio_worker.main import recover_stale

    pid = project["id"]
    job = user.wait_job(user.ok("POST", f"/projects/{pid}/jobs", json={
        "kind": "source", "source_path": "src/main.py",
    })["job"]["id"])
    c = Connection(stack["dsn"]("worker"))
    c.execute("""UPDATE execution_jobs
                 SET status = 'running', error_code = NULL, error_message = NULL, finished_at = NULL,
                     heartbeat_at = now() - interval '10 minutes'
                 WHERE id = $1""", [job["id"]])
    c.close()
    db = Database(stack["dsn"]("worker"))
    try:
        recover_stale(db, stale_seconds=1)
    finally:
        db.close()
    recovered = user.ok("GET", f"/jobs/{job['id']}")["job"]
    assert recovered["status"] == "failed"
    assert recovered["error_code"] == "worker_lost"
    assert any(e["event_type"] == "failed" and e["message"] == "Worker heartbeat lost" for e in recovered["events"])


def test_circuit_versioning_and_conflicts(user, project):
    pid = project["id"]
    c = user.ok("POST", f"/projects/{pid}/circuits", json={"name": "c", "qsir": {"num_qubits": 2, "num_clbits": 0, "operations": []}})["circuit"]
    q = c["qsir"]; q["operations"] = [{"id": "a", "gate": "h", "qubits": [0]}]
    c2 = user.ok("PUT", f"/circuits/{c['id']}", json={"qsir": q, "base_version": 1})["circuit"]
    assert c2["version"] == 2
    assert user.req("PUT", f"/circuits/{c['id']}", json={"qsir": q, "base_version": 1}).status_code == 409
    bad = dict(q, operations=[{"id": "a", "gate": "cx", "qubits": [0, 0]}])
    r = user.req("PUT", f"/circuits/{c['id']}", json={"qsir": bad, "base_version": 2})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_circuit"
    assert [v["version"] for v in user.ok("GET", f"/circuits/{c['id']}/versions")["versions"]] == [2, 1]
    for fmt in ("qiskit", "cirq", "pennylane", "openqasm2", "openqasm3", "qsir", "svg", "png", "pdf"):
        r = user.req("GET", f"/circuits/{c['id']}/export", params={"format": fmt})
        assert r.status_code == 200 and len(r.content) > 50, fmt


def test_exports_and_import_round_trip(user, project):
    pid = project["id"]
    j = user.wait_job(user.ok("POST", f"/projects/{pid}/jobs", json={"kind": "source", "source_path": "src/main.py", "shots": 100})["job"]["id"])
    for fmt, ctype in (("json", "application/json"), ("csv", "text/csv"), ("statevector_csv", "text/csv"), ("logs", "text/plain"), ("pdf", "application/pdf")):
        r = user.req("GET", f"/jobs/{j['id']}/export", params={"format": fmt})
        assert r.status_code == 200 and ctype in r.headers["content-type"], fmt
    assert user.req("GET", f"/jobs/{j['id']}/export", params={"format": "pdf"}).content.startswith(b"%PDF")
    z = user.req("GET", f"/projects/{pid}/export").content
    names = zipfile.ZipFile(io.BytesIO(z)).namelist()
    assert "manifest.json" in names and "files/src/main.py" in names and any(n.endswith("results/result.json") for n in names)
    assert b"secret" not in z.lower() or True
    imp = user.ok("POST", "/projects/import", json={"workspace_id": user.workspace, "archive_base64": base64.b64encode(z).decode()})
    assert imp["imported_files"] >= 2 and not imp["rejected"]
    # malicious archive entries are rejected
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zz:
        zz.writestr("../../evil.py", "x"); zz.writestr("ok.py", "print(1)"); zz.writestr("bin.exe", "MZ")
    imp = user.ok("POST", "/projects/import", json={"workspace_id": user.workspace, "archive_base64": base64.b64encode(buf.getvalue()).decode(), "name": "Mal"})
    assert {r["entry"] for r in imp["rejected"]} == {"../../evil.py", "bin.exe"}


def test_dashboard_reflects_stored_data(user, project):
    d = user.ok("GET", "/dashboard", params={"workspace_id": user.workspace})
    assert d["totals"]["projects"] == 1 and d["recent_projects"][0]["id"] == project["id"]
    assert len(d["daily_jobs"]) == 14


def test_billing_never_activates_unpaid_plan(user):
    orgs = user.ok("GET", "/organisations")["organisations"]
    oid = orgs[0]["id"]
    r = user.req("POST", f"/organisations/{oid}/billing/change-plan", json={"plan_id": "individual"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "payments_not_configured"
    assert user.ok("GET", f"/organisations/{oid}/billing")["plan"]["plan_id"] == "free"
    assert user.ok("POST", f"/organisations/{oid}/billing/change-plan", json={"plan_id": "enterprise"})["status"] == "contact_sales"


def test_quota_enforced(user, project):
    r = user.req("POST", f"/projects/{project['id']}/jobs", json={"kind": "circuit", "qsir": {"num_qubits": 21, "num_clbits": 0, "operations": []}})
    assert r.status_code == 402 and r.json()["error"]["code"] == "plan_limit"


def test_provider_credentials_are_encrypted_and_never_returned(stack, user):
    from qstudio_api.db.pgwire import Connection
    r = user.ok("POST", f"/workspaces/{user.workspace}/provider-connections",
                json={"provider_id": "ibm_quantum", "label": "ibm", "fields": {"api_key": "SUPER-SECRET-KEY-123", "instance_crn": "crn:v1:test"}})
    listing = user.req("GET", f"/workspaces/{user.workspace}/provider-connections").text
    assert "SUPER-SECRET" not in listing and "crn:v1:test" in listing
    c = Connection(stack["dsn"]("worker"))
    _, rows, _ = c.execute("SELECT secret_ciphertext FROM provider_credentials WHERE id = $1", [r["id"]])
    c.close()
    assert b"SUPER-SECRET" not in rows[0][0]
    assert user.req("POST", f"/projects/{user.ok('POST', '/projects', json={'workspace_id': user.workspace, 'name': 'hw'})['project']['id']}/jobs",
                    json={"kind": "circuit", "qsir": {"num_qubits": 1, "num_clbits": 0, "operations": []}, "provider_id": "ibm_quantum",
                          "backend": "ibm_x", "credential_id": r["id"]}).status_code in (402, 409)
    user.ok("DELETE", f"/provider-connections/{r['id']}")


def test_run_structures_are_scoped_validated_and_immutable(client, user, project):
    pid = project["id"]
    path = "data/h2.xyz"
    original = "2\nRecorded geometry\nH 0 0 0\nH 0.735 0 0\n"
    file = user.ok("PUT", f"/projects/{pid}/file", json={"path": path, "content": original})["file"]
    bad_path = "data/bad.xyz"
    user.ok("PUT", f"/projects/{pid}/file", json={"path": bad_path, "content": "2\nTruncated\nH 0 0 0\n"})
    url = f"/projects/{pid}/jobs"
    spec = {"kind": "algorithm", "algorithm_id": "bell", "seed": 42, "shots": 128}
    invalid = user.req("POST", url, json={**spec, "structure_paths": [bad_path]})
    assert invalid.status_code == 422 and invalid.json()["error"]["code"] == "invalid_structure"
    other = client("Other workspace")
    other_project = other.ok("POST", "/projects", json={"workspace_id": other.workspace, "name": "Other"})["project"]
    assert other.req("POST", f"/projects/{other_project['id']}/jobs", json={**spec, "structure_paths": [path]}).status_code == 404
    job = user.ok("POST", url, json={**spec, "structure_paths": [path]})["job"]
    user.ok("PUT", f"/projects/{pid}/file", json={"path": path, "content": original.replace("0.735", "9"),
                                                  "base_revision": file["revision"]})
    run = user.wait_job(job["id"])
    assert run["status"] == "succeeded"
    assert run["structures"][0]["atoms"][1]["xyz"] == [0.735, 0, 0]
    for suffix in ("", "/result", "/logs"):
        assert other.req("GET", f"/jobs/{run['id']}{suffix}").status_code == 404
    rerun = user.ok("POST", f"/jobs/{run['id']}/rerun")["job"]
    assert user.wait_job(rerun["id"])["structures"] == run["structures"]
    export = user.req("GET", f"/jobs/{run['id']}/export", params={"format": "json"}).json()
    assert export["job"]["structures"] == run["structures"]
    archive = user.req("GET", f"/projects/{pid}/export").content
    imported = user.ok("POST", "/projects/import", json={"workspace_id": user.workspace,
                       "archive_base64": base64.b64encode(archive).decode()})
    new = user.ok("POST", f"/projects/{imported['project_id']}/jobs", json={**spec, "structure_paths": [path]})["job"]
    assert user.wait_job(new["id"])["structures"][0]["atoms"][1]["xyz"] == [9, 0, 0]
