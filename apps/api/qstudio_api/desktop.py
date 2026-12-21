"""Desktop-only runtime. This module is not an entry point of the hosted API."""
from __future__ import annotations

import hmac
import json
import os
import secrets
import socket
import subprocess
import sys
import uuid
from pathlib import Path

import uvicorn
from starlette.responses import Response

from .app import create_app
from .db import Database
from .db.pgwire import Connection
from .routes.auth import create_personal_tenant
from .security import token_hash

LOCAL_USER = uuid.UUID("ef2d5038-a01d-4418-943f-80a14e63d987")


def provision(dsn: str, token: str) -> None:
    db = Database(dsn)
    try:
        with db.tx(LOCAL_USER) as tx:
            if not tx.fetchval("SELECT 1 FROM users WHERE id = $1", LOCAL_USER):
                tx.execute("""INSERT INTO users (id,email,display_name,status)
                              VALUES ($1,'local@qstudio.invalid','Local Researcher','active')""", LOCAL_USER)
                tx.execute("INSERT INTO user_preferences (user_id) VALUES ($1)", LOCAL_USER)
                create_personal_tenant(tx, LOCAL_USER, "Local Researcher")
            tx.execute("DELETE FROM sessions WHERE user_id = $1", LOCAL_USER)
            tx.execute("""INSERT INTO sessions(user_id,token_hash,csrf_token,expires_at)
                          VALUES ($1,$2,$3,now() + interval '30 days')""",
                       LOCAL_USER, token_hash(token), secrets.token_hex(32))
    finally:
        db.close()


class DesktopBoundary:
    def __init__(self, app, token: str, origin: str):
        self.app, self.token, self.origin = app, token, origin

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        expected_host = self.origin.removeprefix("http://").encode()
        allowed_origin = headers.get(b"origin", self.origin.encode()) == self.origin.encode()
        authorized = hmac.compare_digest(headers.get(b"x-qstudio-desktop", b""), self.token.encode())
        if not authorized or not allowed_origin or headers.get(b"host") != expected_host:
            return await Response(status_code=403)(scope, receive, send)
        path = scope["path"]
        if path.startswith("/api/v1/auth/") and path != "/api/v1/auth/session":
            return await Response(status_code=404)(scope, receive, send)
        # Do not accept caller-provided cookies or bearer identities on this transport.
        clean = [(key, value) for key, value in scope["headers"]
                 if key not in {b"authorization", b"cookie", b"x-qstudio-desktop"}]
        clean.append((b"cookie", f"qs_session={self.token}".encode()))
        return await self.app({**scope, "headers": clean}, receive, send)


def main():
    base = Path(sys.argv[1]).resolve()
    pg = Path(sys.argv[2]).resolve()
    repo = Path(__file__).resolve().parents[3]
    windows = sys.platform == "win32"
    # PostgreSQL drops Windows administrator permissions. Inherit the private
    # user profile ACL so its restricted process can still access the directory.
    base.mkdir(parents=True, exist_ok=True, mode=0o777 if windows else 0o700)
    inputs = json.loads(sys.stdin.readline())
    native_suffix = ".exe" if windows else ""
    data = base / "qstudio.sqlite3"
    log_path = base / "sqlite.log"
    secret = base / "runtime.json"
    if not secret.exists():
        fd = os.open(secret, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as stream:
            json.dump({key: secrets.token_urlsafe(32) for key in
                       ("admin", "owner", "app", "worker", "crypto")}, stream)
    creds = json.loads(secret.read_text(encoding="utf-8"))

    worker = None
    try:
        def dsn(role, database="qstudio"):
            return f"sqlite:///{data}"

        import base64
        key = base64.urlsafe_b64decode(creds["crypto"] + "=")
        os.environ.update(
            MASTER_DATABASE_URL=dsn("admin", "postgres"),
            MIGRATION_DATABASE_URL=dsn("owner"), DATABASE_URL=dsn("app"),
            WORKER_DATABASE_URL=dsn("worker"),
            QSTUDIO_SECRET_KEY=base64.b64encode(key).decode("ascii"),
            QSTUDIO_ENV="desktop", QSTUDIO_STORAGE_DIR=str(base / "objects"),
            QSTUDIO_EMAIL_VERIFICATION="false", QSTUDIO_WORKER_ROLES="simulation",
            QSTUDIO_WORKER_HEARTBEAT_FILE=str(base / "worker.heartbeat"),
            QSTUDIO_COOKIE_SECURE="false", QSTUDIO_DB_POOL="8",
            MPLCONFIGDIR=str(base / "matplotlib"),
            OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
            **{f"QSTUDIO_DB_{r.upper()}_PASSWORD": creds[r] for r in ("owner", "app", "worker")},
        )
        from .db.sqlite_schema import initialize
        from .config import Settings
        initialize(data, Path(os.environ.get("QSTUDIO_MIGRATIONS_DIR", Path(repo) / "database" / "migrations")))
        provision(dsn("app"), inputs["token"])
        worker = subprocess.Popen([sys.executable, "-m", "qstudio_worker.main"],
                                  stdout=sys.stderr, stdin=subprocess.DEVNULL)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
            application = DesktopBoundary(create_app(Settings(public_url=origin)), inputs["token"], origin)
            server = uvicorn.Server(uvicorn.Config(application, access_log=False))
            import threading

            def shutdown_on_parent_exit():
                # EOF also covers an abrupt Electron exit.
                sys.stdin.read()
                server.should_exit = True

            threading.Thread(target=shutdown_on_parent_exit, daemon=True).start()
            print(json.dumps({"origin": origin}), flush=True)
            server.run(sockets=[listener])
    finally:
        if worker:
            worker.terminate()
            try:
                worker.wait(timeout=8)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()


if __name__ == "__main__":
    main()
