"""Tenant isolation: other tenants' data is invisible via the API *and* at the database layer (RLS)."""
import uuid

import pytest

from qstudio_api.db.pgwire import Connection

pytestmark = pytest.mark.integration


@pytest.fixture
def two_tenants(client):
    a, b = client("Alice"), client("Bob")
    pa = a.ok("POST", "/projects", json={"workspace_id": a.workspace, "name": "Alice secret", "template": "qiskit"})["project"]
    job = a.ok("POST", f"/projects/{pa['id']}/jobs", json={"kind": "source", "source_path": "src/main.py", "shots": 64, "seed": 1})["job"]
    a.wait_job(job["id"])
    circ = a.ok("POST", f"/projects/{pa['id']}/circuits", json={"name": "c"})["circuit"]
    return a, b, pa, job, circ


def test_api_object_level_access_denied(two_tenants):
    a, b, pa, job, circ = two_tenants
    for path in (f"/projects/{pa['id']}", f"/projects/{pa['id']}/files", f"/projects/{pa['id']}/file?path=src/main.py",
                 f"/jobs/{job['id']}", f"/jobs/{job['id']}/result", f"/jobs/{job['id']}/logs", f"/circuits/{circ['id']}",
                 f"/projects/{pa['id']}/export", f"/workspaces/{a.workspace}", f"/dashboard?workspace_id={a.workspace}"):
        r = b.req("GET", path)
        assert r.status_code in (403, 404), (path, r.status_code)
    # writes
    assert b.req("PUT", f"/projects/{pa['id']}/file", json={"path": "src/x.py", "content": "x"}).status_code in (403, 404)
    assert b.req("POST", f"/projects/{pa['id']}/jobs", json={"kind": "circuit", "circuit_id": circ["id"]}).status_code in (403, 404)
    assert b.req("DELETE", f"/projects/{pa['id']}").status_code in (403, 404)
    assert b.req("POST", "/projects", json={"workspace_id": a.workspace, "name": "intrude"}).status_code in (403, 404)
    # listings never leak
    assert all(p["id"] != pa["id"] for p in b.ok("GET", "/projects")["projects"])
    assert b.ok("GET", "/dashboard")["totals"]["projects"] == 0  # Bob owns nothing; Alice's project is invisible

def test_database_rls_blocks_cross_tenant_reads(stack, two_tenants):
    a, b, pa, job, circ = two_tenants
    c = Connection(stack["dsn"]("app"))
    try:
        # No tenant context: nothing visible.
        _, rows, _ = c.execute("SELECT count(*) FROM projects WHERE id = $1", [pa["id"]])
        assert rows[0][0] == 0
        for uid, expected in ((b.user["id"], 0), (a.user["id"], 1)):
            c.execute("BEGIN")
            c.execute("SELECT set_config('app.user_id', $1, true)", [uid])
            for table, col, val in (("projects", "id", pa["id"]), ("execution_jobs", "id", job["id"]), ("circuits", "id", circ["id"]),
                                    ("project_files", "project_id", pa["id"]), ("execution_results", "job_id", job["id"])):
                _, rows, _ = c.execute(f"SELECT count(*) > 0 FROM {table} WHERE {col} = $1", [val])
                assert rows[0][0] == bool(expected), (table, uid)
            c.execute("ROLLBACK")
        # Writes into another tenant's workspace are rejected by policy.
        c.execute("BEGIN")
        c.execute("SELECT set_config('app.user_id', $1, true)", [b.user["id"]])
        with pytest.raises(Exception) as ei:
            c.execute("INSERT INTO projects (workspace_id, owner_id, name) VALUES ($1, $2, 'x')", [a.workspace, b.user["id"]])
        assert getattr(ei.value, "sqlstate", None) == "42501"
        c.execute("ROLLBACK")
    finally:
        c.close()


def test_audit_log_is_append_only_for_app_role(stack, two_tenants):
    c = Connection(stack["dsn"]("app"))
    try:
        with pytest.raises(Exception) as ei:
            c.execute("DELETE FROM audit_logs")
        assert getattr(ei.value, "sqlstate", None) == "42501"
    finally:
        c.close()


def test_role_permissions_within_workspace(client, stack):
    owner, viewer = client("Owner"), client("Viewer")
    org = owner.ok("POST", "/organisations", json={"name": f"Lab {uuid.uuid4().hex[:4]}"})
    ws = org["default_workspace_id"]
    owner.ok("POST", f"/workspaces/{ws}/invitations", json={"email": viewer.email, "role": "viewer"})
    import re, requests
    msg = [m for m in requests.get(stack["base"] + "/api/v1/dev/outbox", params={"to": viewer.email}).json()["messages"] if m["kind"] == "invitation"][0]
    viewer.ok("POST", "/invitations/accept", json={"token": re.search(r"token=([\w-]+)", msg["action_url"]).group(1)})
    p = owner.ok("POST", "/projects", json={"workspace_id": ws, "name": "Shared", "template": "qiskit"})["project"]
    assert viewer.req("GET", f"/projects/{p['id']}").status_code == 200
    assert viewer.req("PUT", f"/projects/{p['id']}/file", json={"path": "src/x.py", "content": "x"}).status_code == 403
    assert viewer.req("POST", f"/projects/{p['id']}/jobs", json={"kind": "source", "source_path": "src/main.py"}).status_code == 403
    assert viewer.req("POST", f"/workspaces/{ws}/invitations", json={"email": "x@example.com"}).status_code == 403
    owner.ok("PATCH", f"/workspaces/{ws}/members/{viewer.user['id']}", json={"role": "developer"})
    assert viewer.req("PUT", f"/projects/{p['id']}/file", json={"path": "src/x.py", "content": "x"}).status_code == 200
    # private project hidden from non-owner developers
    priv = owner.ok("POST", "/projects", json={"workspace_id": ws, "name": "Private", "visibility": "private"})["project"]
    assert viewer.req("GET", f"/projects/{priv['id']}").status_code == 404
