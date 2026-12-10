"""Knowledge Copilot API, security and tenancy tests (live API + PostgreSQL; no network beyond the local DB)."""
from __future__ import annotations

import socket

import pytest
import requests

pytestmark = pytest.mark.integration

BELL = {"num_qubits": 2, "num_clbits": 2, "operations": [
    {"id": "h", "gate": "h", "qubits": [0]}, {"id": "cx", "gate": "cx", "qubits": [0, 1]},
    {"id": "m0", "gate": "measure", "qubits": [0], "clbits": [0]}, {"id": "m1", "gate": "measure", "qubits": [1], "clbits": [1]}]}
QISKIT_PARTIAL = """from qiskit import QuantumCircuit
qc = QuantumCircuit(2, 2)
qc.h(0)
qc.initialize([1, 0], 1)
qc.cx(0, 1)
qc.measure([0, 1], [0, 1])
"""


@pytest.fixture
def kc(client):
    u = client("Knowledge User")
    p = u.ok("POST", "/projects", json={"workspace_id": u.workspace, "name": "KC"})["project"]
    c = u.ok("POST", f"/projects/{p['id']}/circuits", json={"name": "bell", "qsir": BELL})["circuit"]
    return u, p, c


def resolve(u, **body):
    return u.req("POST", "/knowledge-copilot/resolve", json=body)


def ok(u, **body):
    r = resolve(u, **body)
    assert r.status_code == 200, r.text
    return r.json()["response"]


def facts(resp):
    return {f["label"]: f["value"] for f in resp["facts"]}


def test_requires_authentication(stack):
    s = requests.Session()
    for m, path in (("GET", "/knowledge-copilot/status"), ("GET", "/knowledge-copilot/search?q=export"),
                    ("GET", "/knowledge-copilot/articles/export-formats")):
        assert s.request(m, stack["base"] + "/api/v1" + path).status_code == 401
    assert s.post(stack["base"] + "/api/v1/knowledge-copilot/resolve", json={"query": "x"}).status_code in (401, 403)


def test_status_is_local_only(kc):
    u, _, _ = kc
    st = u.ok("GET", "/knowledge-copilot/status")
    assert st["mode"] == "local_knowledge" and st["external_provider"] is None
    assert st["articles"] >= 90 and "No external AI provider" in st["notice"]
    legacy = u.ok("GET", "/copilot/status")
    assert legacy["provider"] is None and legacy["model"] is None


def test_search_ranking_aliases_phrases_filters_and_pagination(kc):
    u, _, _ = kc
    r = u.ok("GET", "/knowledge-copilot/search", params={"q": "export results csv"})
    assert r["results"][0]["slug"] == "export-formats" and "⟦" in (r["results"][0]["highlight"] or "")
    assert u.ok("GET", "/knowledge-copilot/search", params={"q": "cnot"})["results"][0]["slug"] == "gate-cx"
    assert u.ok("GET", "/knowledge-copilot/search", params={"q": "worker_lost"})["results"][0]["slug"] == "worker-lost"
    phrase = u.ok("GET", "/knowledge-copilot/search", params={"q": '"partial fidelity"'})
    assert phrase["results"][0]["slug"] == "conversion-fidelity"
    gates = u.ok("GET", "/knowledge-copilot/search", params={"q": "gate", "category": "gates", "limit": 3})
    assert gates["results"] and all(x["category"] == "gates" for x in gates["results"]) and len(gates["results"]) <= 3
    p1 = u.ok("GET", "/knowledge-copilot/search", params={"q": "", "limit": 5, "offset": 0})
    p2 = u.ok("GET", "/knowledge-copilot/search", params={"q": "", "limit": 5, "offset": 5})
    assert p1["total"] >= 90 and {x["slug"] for x in p1["results"]}.isdisjoint({x["slug"] for x in p2["results"]})
    fb = u.ok("GET", "/knowledge-copilot/search", params={"q": "histogramz shots"})
    assert fb["total"] >= 1
    none = u.ok("GET", "/knowledge-copilot/search", params={"q": "zzqxv"})
    assert none["total"] == 0 and none["results"] == []
    assert u.req("GET", "/knowledge-copilot/search", params={"category": "../../etc"}).status_code == 422
    assert u.req("GET", "/knowledge-copilot/search", params={"source": "/etc/passwd"}).status_code == 422
    cats = u.ok("GET", "/knowledge-copilot/categories")["categories"]
    assert {c["category"] for c in cats} >= {"product", "gates", "jobs", "diagnostics"}


def test_articles(kc):
    u, _, _ = kc
    a = u.ok("GET", "/knowledge-copilot/articles/export-formats")["article"]
    assert a["title"] == "Export formats" and a["source_path"] == "knowledge/product/export-formats.md"
    assert a["related"] and a["content_hash"].startswith("sha256:")
    assert u.req("GET", "/knowledge-copilot/articles/nope-not-here").status_code == 404
    assert u.req("GET", "/knowledge-copilot/articles/..%2F..%2Fetc").status_code == 404


def test_private_project_content_is_never_searchable(kc, client):
    u, p, _ = kc
    u.ok("PUT", f"/projects/{p['id']}/file", json={"path": "secret.py", "content": "# zebracornflux unique token"})
    other = client("Other")
    for who in (u, other):
        assert who.ok("GET", "/knowledge-copilot/search", params={"q": "zebracornflux"})["total"] == 0


def test_explain_circuit_uses_real_qsir(kc):
    u, _, c = kc
    r = ok(u, intent="EXPLAIN_CIRCUIT", circuit_id=c["id"])
    f = facts(r)
    assert f["Qubits"] == 2 and f["Classical bits"] == 2 and f["Depth"] == 3 and f["Circuit hash"].startswith("sha256:")
    assert f["Measurements"] == "all terminal"
    gate_rows = next(s for s in r["sections"] if s["title"] == "Gate-by-gate")["rows"]
    assert gate_rows[1]["label"] == "CX q0 → q1" and "Bell-state" in gate_rows[1]["context"]
    assert gate_rows[0]["article"] == "gate-h"
    assert any(s["label"] == "Verified from QSIR" for s in r["sources"])
    assert any(a["slug"] == "algorithm-bell" for a in r["related_articles"])
    exports = next(s for s in r["sections"] if s["title"].startswith("Export formats"))["rows"]
    assert {x["label"] for x in exports} >= {"qiskit", "openqasm3", "qsir"}
    g = ok(u, intent="EXPLAIN_GATE", circuit_id=c["id"], selected_gate_index=1)
    assert g["title"] == "CX q0 → q1"
    assert resolve(u, intent="EXPLAIN_GATE", circuit_id=c["id"], selected_gate_index=99).status_code == 422
    assert ok(u, query="What is the H gate?")["title"].startswith("H gate")


def test_explain_static_diagnostics(kc):
    u, p, _ = kc
    u.ok("PUT", f"/projects/{p['id']}/file", json={"path": "partial.py", "content": QISKIT_PARTIAL})
    fid = next(f["id"] for f in u.ok("GET", f"/projects/{p['id']}/files")["files"] if f["path"] == "partial.py")
    r = ok(u, intent="EXPLAIN_DIAGNOSTIC", file_id=fid)
    rows = next(s for s in r["sections"] if s["title"] == "Diagnostics")["rows"]
    d = next(x for x in rows if x["severity"] == "error")
    assert d["line"] == 4 and d["code"] == "qsir_unrepresentable_api"
    assert facts(r)["Conversion fidelity"] == "partial"
    one = ok(u, intent="EXPLAIN_DIAGNOSTIC", file_id=fid, diagnostic_id=d["id"])
    f = facts(one)
    assert f["Diagnostic code"] == "qsir_unrepresentable_api" and f["Line"] == 4 and f["Can Q-Studio convert it?"] == "no"
    assert "initialize" in f["Construct"]
    assert resolve(u, intent="EXPLAIN_DIAGNOSTIC", file_id=fid, diagnostic_id="u99").status_code == 404
    code_only = ok(u, query="explain unbound_parameter")
    assert code_only["intent"] == "EXPLAIN_DIAGNOSTIC" and "unbound_parameter" in code_only["title"]


def test_diagnose_failed_job_from_real_events(kc):
    u, p, _ = kc
    j = u.wait_job(u.ok("POST", f"/projects/{p['id']}/jobs", json={"kind": "native", "source": "raise ValueError('boom')"})["job"]["id"])
    assert j["status"] == "failed"
    r = ok(u, query="Why did this job fail?", job_id=j["id"])
    assert r["intent"] == "DIAGNOSE_JOB" and r["confidence"] == "verified"
    f = facts(r)
    assert f["Status"] == "failed" and f["Error code"] == j["error_code"] and f["Hardware run"] == "no"
    assert f["Could retrying create a provider charge?"].startswith("No")
    timeline = next(s for s in r["sections"] if s["title"].startswith("Timeline"))["rows"]
    assert [e["value"] for e in timeline][-1] == "failed"
    assert any(s["label"] == "Verified from job timeline" for s in r["sources"])
    assert any("did not inspect" in x for x in r["limitations"])
    general = ok(u, query="Explain worker_lost")
    assert general["title"].startswith("Worker stopped responding") and facts(general)["Retry guidance"]


def test_explain_result_and_compare(kc):
    u, p, c = kc
    a = u.wait_job(u.ok("POST", f"/projects/{p['id']}/jobs", json={"kind": "circuit", "circuit_id": c["id"], "shots": 500, "seed": 1})["job"]["id"])
    b = u.wait_job(u.ok("POST", f"/projects/{p['id']}/jobs", json={"kind": "circuit", "circuit_id": c["id"], "shots": 500, "seed": 2})["job"]["id"])
    r = ok(u, intent="EXPLAIN_RESULT", job_id=a["id"])
    f = facts(r)
    assert f["Result type"] == "ideal simulation" and f["Shots observed"] == 500 and f["Seed"] == 1
    assert f["Statevector"].startswith("present")
    top = next(s for s in r["sections"] if s["title"] == "Most frequent outcomes")["rows"]
    assert {x["label"] for x in top} == {"00", "11"} and all(x["exact_probability"] == pytest.approx(0.5) for x in top)
    cmp_ = ok(u, query="Compare these runs", job_ids=[a["id"], b["id"]])
    dist = next(s for s in cmp_["sections"] if s["title"] == "Distribution distances")["rows"][0]
    assert dist["value"].startswith("TVD") and "winner" not in str(cmp_["sections"]).lower()
    one = ok(u, intent="COMPARE_RUNS", job_ids=[a["id"]])
    assert one["confidence"] == "unavailable"


def test_backend_compatibility_from_capability_data(kc):
    u, _, c = kc
    r = ok(u, query="Can this circuit run on IBM?", circuit_id=c["id"])
    assert r["intent"] == "CHECK_BACKEND_COMPATIBILITY"
    f = facts(r)
    assert f["Support level"] == "adapter" and f["Verified against a live account"] == "no"
    why = next(s for s in r["sections"] if s["title"] == "Why it cannot run")["rows"]
    assert any("does not include hardware jobs" in x["label"] for x in why)      # free plan, verified
    local = ok(u, intent="CHECK_BACKEND_COMPATIBILITY", circuit_id=c["id"], provider_id="qstudio_local", backend="statevector")
    assert local["summary"].startswith("No incompatibility")


def test_templates_docs_and_unknown(kc):
    u, _, _ = kc
    t = ok(u, query="Show Grover templates")
    rows = next(s for s in t["sections"] if s["title"] == "Templates")["rows"]
    assert rows[0]["label"] == "Grover's search" and rows[0]["href"] == "/app/algorithms/grover"
    d = ok(u, query="How do I export experiment results?")
    assert d["intent"] == "EXPORT_HELP" and d["title"] == "Export formats"
    unk = ok(u, query="tell me a joke about cats")
    assert unk["intent"] == "UNKNOWN" and unk["confidence"] == "unsupported"
    assert "Q-Studio does not have enough verified information to answer this." in unk["summary"]
    assert [a["label"] for a in unk["recommended_actions"]][0] == "Explain selected circuit"


def test_cross_workspace_context_is_refused(kc, client, stack):
    u, p, c = kc
    j = u.wait_job(u.ok("POST", f"/projects/{p['id']}/jobs", json={"kind": "circuit", "circuit_id": c["id"], "shots": 10})["job"]["id"])
    u.ok("PUT", f"/projects/{p['id']}/file", json={"path": "x.py", "content": QISKIT_PARTIAL})
    fid = next(f["id"] for f in u.ok("GET", f"/projects/{p['id']}/files")["files"] if f["path"] == "x.py")
    exp = j["experiment_id"]
    other = client("Intruder")
    for body in ({"intent": "EXPLAIN_CIRCUIT", "circuit_id": c["id"]}, {"intent": "DIAGNOSE_JOB", "job_id": j["id"]},
                 {"intent": "EXPLAIN_RESULT", "job_id": j["id"]}, {"intent": "EXPLAIN_DIAGNOSTIC", "file_id": fid},
                 {"intent": "COMPARE_RUNS", "job_ids": [j["id"], j["id"]]}, {"intent": "COMPARE_RUNS", "experiment_id": exp},
                 {"intent": "CHECK_BACKEND_COMPATIBILITY", "circuit_id": c["id"], "provider_id": "ibm_quantum"},
                 {"intent": "EXPLAIN_CIRCUIT", "circuit_id": "00000000-0000-0000-0000-000000000000"}):
        r = resolve(other, **body)
        assert r.status_code == 404, (body, r.text)
        assert str(c["id"]) not in r.text and "bell" not in r.text.lower()
    from qstudio_api.db.pgwire import Connection
    conn = Connection(stack["dsn"]("owner"))
    _, rows, _ = conn.execute("SELECT count(*) FROM audit_logs WHERE action = 'knowledge_copilot.context_denied' AND actor_user_id = $1",
                              [other.user["id"]])
    conn.close()
    assert rows[0][0] >= 7


def test_malformed_requests_are_rejected(kc):
    u, _, c = kc
    for body in ({"file_path": "/etc/passwd"}, {"url": "https://example.com"}, {"sql": "select 1"},
                 {"circuit_id": "../../etc"}, {"diagnostic_id": "x; drop"}, {"intent": "RUN_SHELL"},
                 {"backend": "a b; rm -rf"}, {"job_ids": ["nope", "nope2"]}, {"query": "x" * 301},
                 {"storage_key": "ws/x/results/y.json"}):
        assert resolve(u, **body).status_code == 422, body


def test_credentials_never_returned(kc):
    u, _, c = kc
    cred = u.ok("POST", f"/workspaces/{u.workspace}/provider-connections", json={
        "provider_id": "ibm_quantum", "label": "ibm", "fields": {"api_key": "KC-SUPER-SECRET-9911", "instance_crn": "crn:v1:kc"}})
    r = resolve(u, intent="CHECK_BACKEND_COMPATIBILITY", circuit_id=c["id"], provider_id="ibm_quantum",
                backend="ibm_fixture_a", credential_id=cred["id"])
    assert r.status_code == 200 and "KC-SUPER-SECRET-9911" not in r.text
    for q in ("api key", "credential", "KC-SUPER-SECRET-9911"):
        assert "KC-SUPER-SECRET-9911" not in resolve(u, query=q).text


def test_feedback_reindex_health_and_usage_privacy(kc, stack):
    u, _, _ = kc
    assert u.ok("POST", "/knowledge-copilot/feedback", json={"response_kind": "FIND_DOCUMENTATION", "helpful": True,
                                                              "document_slug": "export-formats"})["ok"]
    assert u.req("POST", "/knowledge-copilot/feedback", json={"response_kind": "X", "helpful": True}).status_code == 422
    assert u.req("POST", "/knowledge-copilot/feedback", json={"response_kind": "FIND_DOCUMENTATION", "helpful": True,
                                                              "question": "my secret circuit"}).status_code == 422
    assert u.req("POST", "/knowledge-copilot/reindex").status_code == 403
    assert u.req("GET", "/knowledge-copilot/health").status_code == 403
    from qstudio_api.db.pgwire import Connection
    conn = Connection(stack["dsn"]("owner"))
    conn.execute("UPDATE users SET is_platform_admin = true WHERE id = $1", [u.user["id"]])
    _, cols, _ = conn.execute("""SELECT column_name FROM information_schema.columns WHERE table_name = 'knowledge_usage_daily'""")
    _, fcols, _ = conn.execute("""SELECT column_name FROM information_schema.columns WHERE table_name = 'knowledge_copilot_feedback'""")
    conn.close()
    assert not {"user_id", "workspace_id", "project_id", "query"} & {c[0] for c in cols}
    assert not {"query", "question", "content"} & {c[0] for c in fcols}
    rep = u.ok("POST", "/knowledge-copilot/reindex")["report"]
    assert rep["outcome"] in ("unchanged", "succeeded") and rep["errors"] == []
    h = u.ok("GET", "/knowledge-copilot/health")
    assert any(x["document_slug"] == "export-formats" for x in h["feedback"]) and h["index_runs"]
    assert h["usage_last_30_days"]


def test_legacy_copilot_is_read_only_and_private(kc, client, stack):
    u, p, _ = kc
    from qstudio_api.db.pgwire import Connection
    conn = Connection(stack["dsn"]("owner"))
    conn.execute("""INSERT INTO copilot_messages (project_id, workspace_id, user_id, role, content, provider, model)
                    VALUES ($1,$2,$3,'assistant','old answer','anthropic','m')""", [p["id"], p["workspace_id"], u.user["id"]])
    conn.close()
    h = u.ok("GET", f"/projects/{p['id']}/copilot")
    assert h["read_only"] and h["messages"][0]["legacy"] is True and h["messages"][0]["content"] == "old answer"
    r = u.req("POST", f"/projects/{p['id']}/copilot", json={"message": "hi"})
    assert r.status_code == 410 and r.json()["error"]["code"] == "legacy_copilot_disabled"
    assert client("Stranger").req("GET", f"/projects/{p['id']}/copilot").status_code == 404


def test_resolve_makes_no_outbound_network_calls(kc, stack, monkeypatch):
    """Run the composer in-process with every non-database connection and HTTP client call blocked."""
    from qstudio_api.db import Database
    from qstudio_api.knowledge import compose
    u, p, c = kc
    j = u.wait_job(u.ok("POST", f"/projects/{p['id']}/jobs", json={"kind": "circuit", "circuit_id": c["id"], "shots": 20})["job"]["id"])
    db = Database(stack["dsn"]("app"))
    db_port = int(stack["dsn"]("app").rsplit(":", 1)[1].split("/")[0]) if stack["dsn"]("app").count(":") > 2 else 5432
    real = socket.socket.connect
    attempts = []

    def guarded(self, addr):
        if isinstance(addr, tuple) and addr[1] != db_port:
            attempts.append(addr)
            raise AssertionError(f"outbound connection attempted: {addr}")
        return real(self, addr)
    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(requests.sessions.Session, "request",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("HTTP client used")))
    try:
        for body in ({"intent": "EXPLAIN_CIRCUIT", "circuit_id": c["id"]}, {"intent": "DIAGNOSE_JOB", "job_id": j["id"]},
                     {"intent": "EXPLAIN_RESULT", "job_id": j["id"]}, {"query": "export csv"},
                     {"intent": "CHECK_BACKEND_COMPATIBILITY", "circuit_id": c["id"], "provider_id": "amazon_braket",
                      "backend": "arn:aws:braket:::device/qpu/x"},
                     {"query": "Show QAOA templates"}, {"query": "tell me a joke"}):
            with db.tx(u.user["id"], readonly=True) as t:
                compose.resolve(t, u.user["id"], {"job_ids": [], **body})
    finally:
        db.close()
    assert attempts == []
