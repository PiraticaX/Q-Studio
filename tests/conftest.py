"""Shared fixtures. Integration tests create a throw-away database, apply migrations and start
the real API (uvicorn) and worker processes against it."""
from __future__ import annotations

import os
import re
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "packages/quantum-core"), str(ROOT / "apps/api"), str(ROOT / "apps/worker"), str(ROOT / "tests")]


def _free_port() -> int:
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


@pytest.fixture(scope="session")
def stack(tmp_path_factory):
    admin = os.environ.get("TEST_ADMIN_DATABASE_URL")
    if not admin:
        pytest.skip("Set TEST_ADMIN_DATABASE_URL (PostgreSQL superuser DSN) to run integration tests")
    from qstudio_api.db.pgwire import Connection
    from qstudio_api.db import migrate
    host = re.match(r"postgresql://[^@]+@([^/]+)/", admin).group(1)
    # Reuse existing role passwords when provided (local clusters shared with a dev database);
    # otherwise (CI) roles are created or their passwords reset.
    given = dict(kv.split(":", 1) for kv in os.environ.get("QSTUDIO_TEST_ROLE_PASSWORDS", "").split(",") if ":" in kv)
    pw = {r: given.get(r) or secrets.token_hex(12) for r in ("owner", "app", "worker")}
    dbname = f"qstudio_test_{secrets.token_hex(4)}"
    c = Connection(admin)
    for role, extra in (("owner", ""), ("app", "NOBYPASSRLS"), ("worker", "NOBYPASSRLS")):
        name = f"qstudio_{role}"
        _, rows, _ = c.execute("SELECT 1 FROM pg_roles WHERE rolname = $1", [name])
        if not rows:
            c.simple(f"CREATE ROLE {name} LOGIN PASSWORD '{pw[role]}' {extra}")
        elif role not in given:
            c.simple(f"ALTER ROLE {name} LOGIN PASSWORD '{pw[role]}' {extra}")
    c.simple(f"CREATE DATABASE {dbname} OWNER qstudio_owner")
    c.close()
    c2 = Connection(re.sub(r"/[^/?]+(\?|$)", f"/{dbname}\\1", admin))
    c2.simple("ALTER SCHEMA public OWNER TO qstudio_owner; REVOKE ALL ON SCHEMA public FROM PUBLIC;")
    c2.simple(f"GRANT CONNECT ON DATABASE {dbname} TO qstudio_app, qstudio_worker")
    c2.close()
    dsn = lambda role: f"postgresql://qstudio_{role}:{pw[role]}@{host}/{dbname}"  # noqa: E731
    migrate.up(dsn("owner"), verbose=False)
    tmp = tmp_path_factory.mktemp("stack")
    port = _free_port()
    env = {**os.environ, "DATABASE_URL": dsn("app"), "WORKER_DATABASE_URL": dsn("worker"), "QSTUDIO_ENV": "test",
           "QSTUDIO_PUBLIC_URL": f"http://127.0.0.1:{port}", "QSTUDIO_OUTBOX_DIR": str(tmp / "outbox"),
           "QSTUDIO_STORAGE_DIR": str(tmp / "objects"), "QSTUDIO_AUTH_RATE_LIMIT_PER_MINUTE": "5000",
           "QSTUDIO_RATE_LIMIT_PER_MINUTE": "100000", "QSTUDIO_WORKER_POLL_SECONDS": "0.2",
           # Provider jobs are driven in-process by tests with contract-fixture adapters; the background
           # worker only runs local simulations, so it can never reach a real provider.
           "QSTUDIO_WORKER_ROLES": "simulation",
           # The API process uses contract-fixture provider transports (honoured only with QSTUDIO_ENV=test).
           "QSTUDIO_TEST_PROVIDER_FAKES": "fixtures.provider_fakes",
           "PYTHONPATH": os.pathsep.join(str(ROOT / p) for p in ("packages/quantum-core", "apps/api", "apps/worker", "tests"))}
    api = subprocess.Popen([sys.executable, "-m", "uvicorn", "qstudio_api.app:app", "--port", str(port), "--log-level", "warning"],
                           cwd=ROOT / "apps/api", env=env, stdout=open(tmp / "api.log", "w"), stderr=subprocess.STDOUT)
    worker = subprocess.Popen([sys.executable, "-m", "qstudio_worker.main"], cwd=ROOT, env=env,
                              stdout=open(tmp / "worker.log", "w"), stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    import requests
    for _ in range(100):
        try:
            if requests.get(base + "/readyz", timeout=1).status_code == 200:
                break
        except requests.RequestException:
            time.sleep(0.1)
    else:
        raise RuntimeError("API did not start: " + (tmp / "api.log").read_text())
    yield {"base": base, "dsn": dsn, "outbox": tmp / "outbox", "tmp": tmp, "admin": admin, "db": dbname}
    api.terminate(); worker.terminate(); api.wait(10); worker.wait(10)
    c = Connection(admin)
    c.simple(f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{dbname}'")
    c.simple(f"DROP DATABASE IF EXISTS {dbname}")
    c.close()


class Client:
    """Browser-like API client (session cookie + CSRF header)."""

    def __init__(self, base: str):
        import requests
        self.base = base
        self.s = requests.Session()
        self.csrf = None

    def req(self, method: str, path: str, **kw):
        h = kw.pop("headers", {})
        if self.csrf and method != "GET":
            h["X-CSRF-Token"] = self.csrf
        return self.s.request(method, self.base + "/api/v1" + path, headers=h, timeout=30, **kw)

    def ok(self, method: str, path: str, **kw):
        r = self.req(method, path, **kw)
        assert r.status_code < 400, f"{method} {path} → {r.status_code}: {r.text[:400]}"
        return r.json() if "json" in r.headers.get("content-type", "") else r

    def register(self, stack, name="Test User", verify=True):
        import requests
        email = f"user-{secrets.token_hex(5)}@example.com"
        r = self.ok("POST", "/auth/register", json={"email": email, "password": "Correct-Horse-Battery-9",
                                                     "display_name": name, "accept_terms": True})
        self.csrf, self.email = r["csrf_token"], email
        if verify:
            msgs = requests.get(self.base + "/api/v1/dev/outbox", params={"to": email}).json()["messages"]
            tok = re.search(r"token=([\w-]+)", msgs[0]["action_url"]).group(1)
            self.ok("POST", "/auth/verify-email", json={"token": tok})
        sess = self.ok("GET", "/auth/session")
        self.user = sess["user"]
        self.workspace = sess["workspaces"][0]["id"] if sess["workspaces"] else None
        return self

    def wait_job(self, job_id: str, timeout: float = 60):
        t0 = time.time()
        while time.time() - t0 < timeout:
            j = self.ok("GET", f"/jobs/{job_id}")["job"]
            if j["status"] in ("succeeded", "failed", "cancelled", "timed_out", "unknown"):
                return j
            time.sleep(0.2)
        raise TimeoutError(job_id)


@pytest.fixture
def client(stack):
    return lambda name="Test User", verify=True: Client(stack["base"]).register(stack, name, verify)
