"""ASGI application factory.

Run locally:   uvicorn qstudio_api.app:app --reload --port 8000
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import FileResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import app_state
from .config import REPO_ROOT, Settings
from .db import Database, Json
from .http import ROUTES, ApiError

# Import route modules for their @api registrations.
from .routes import account, auth, circuits, hardware, jobs, knowledge, platform, projects, studio, tenancy  # noqa: F401


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        d = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)), "level": record.levelname,
             "logger": record.name, "msg": record.getMessage()}
        if record.exc_info:
            d["exc"] = self.formatException(record.exc_info)
        return json.dumps(d)


def configure_logging(settings: Settings) -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonLogFormatter() if settings.is_production else logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [h]
    root.setLevel(os.environ.get("QSTUDIO_LOG_LEVEL", "INFO"))


class RateLimiter:
    """Fixed-window per-key limiter (per process). AWS WAF rate rules provide the global limit."""

    def __init__(self):
        self._lock = threading.Lock()
        self._win: dict[str, list] = defaultdict(lambda: [0, 0.0])

    def check(self, key: str, limit: int) -> None:
        now = time.time()
        with self._lock:
            w = self._win[key]
            if now - w[1] >= 60:
                w[0], w[1] = 0, now
            w[0] += 1
            if w[0] > limit:
                raise ApiError(429, "rate_limited", "Too many requests. Slow down and try again shortly.")
            if len(self._win) > 50_000:
                self._win.clear()


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Content-Security-Policy": ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline' "
                                "https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com data:; "
                                "script-src 'self' 'wasm-unsafe-eval'; worker-src 'self' blob:; connect-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'; "
                                "form-action 'self' https://accounts.google.com"),
}


class SecurityHeaders:
    def __init__(self, app, hsts: bool):
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", [])]
                names = {k.lower() for k, _ in headers}
                for k, v in SECURITY_HEADERS.items():
                    if k.lower().encode() not in names:
                        headers.append((k.lower().encode(), v.encode()))
                if self.hsts:
                    headers.append((b"strict-transport-security", b"max-age=63072000; includeSubDomains"))
                if scope["path"].startswith("/api/"):
                    headers.append((b"cache-control", b"no-store"))
                message["headers"] = headers
            await send(message)

        return await self.app(scope, receive, send_wrapper)


def _install_test_provider_fakes(settings: Settings) -> None:
    """Automated tests only: swap provider transports for contract-fixture fakes so the API process
    never reaches a real provider. Ignored unless QSTUDIO_ENV=test on a loopback URL."""
    module = os.environ.get("QSTUDIO_TEST_PROVIDER_FAKES")
    if not module or settings.env != "test" or not settings.dev_tools_enabled:
        return
    import importlib
    importlib.import_module(module).install()
    logging.getLogger("qstudio").warning("provider adapters replaced by test fakes (%s)", module)


def _sync_providers(db: Database) -> None:
    from qstudio_quantum.providers import provider_catalogue
    with db.tx() as t:
        for p in provider_catalogue():
            t.execute("""INSERT INTO quantum_providers (id, name, paradigm, support, catalogue) VALUES ($1,$2,$3,$4,$5)
                         ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, paradigm = EXCLUDED.paradigm,
                         support = EXCLUDED.support, catalogue = EXCLUDED.catalogue, updated_at = now()""",
                      p["id"], p["name"], p["paradigm"], p["support"], Json(p))


def create_app(settings: Settings | None = None) -> Starlette:
    settings = settings or Settings()
    settings.validate()
    configure_logging(settings)
    db = Database(settings.database_url, max_connections=int(os.environ.get("QSTUDIO_DB_POOL", "16")))
    app_state.init(settings)

    routes: list = list(ROUTES)
    brand = REPO_ROOT / "brand"
    routes.append(Mount("/brand", StaticFiles(directory=str(brand)), name="brand"))
    dist: Path = settings.web_dist
    if settings.serve_web and dist.exists():
        routes.append(Mount("/assets", StaticFiles(directory=str(dist / "assets")), name="assets"))

        async def spa(request):
            path = request.path_params.get("path", "")
            if os.environ.get("QSTUDIO_DESKTOP_SITE") == "1" and settings.env != "desktop":
                pages = {"", "download", "docs", "docs/desktop", "releases", "support", "privacy/desktop"}
                assets = {"desktop-brand.png", "desktop-site.css", "desktop-releases.json"}
                clean = path.rstrip("/")
                if clean in pages or clean in assets:
                    relative = clean + "/index.html" if clean in pages and clean else clean or "index.html"
                    static = dist / "desktop-site" / relative
                    if static.is_file():
                        return FileResponse(static, headers={"Cache-Control": "no-cache"})
            candidate = (dist / path).resolve()
            if path and candidate.is_relative_to(dist.resolve()) and candidate.is_file():
                return FileResponse(candidate)
            if path.startswith("api/"):
                return Response('{"error":{"code":"not_found","message":"Unknown API route"}}', 404, media_type="application/json")
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

        routes.append(Route("/{path:path}", spa, methods=["GET", "HEAD"]))

    middleware = [Middleware(SecurityHeaders, hsts=settings.is_production)]
    if settings.cors_origins:
        middleware.append(Middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                                     allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                                     allow_headers=["content-type", "x-csrf-token", "authorization", "x-request-id"]))

    @contextlib.asynccontextmanager
    async def lifespan(app):
        _install_test_provider_fakes(settings)
        try:
            from .knowledge.index import sync as _sync_knowledge
            report = _sync_knowledge(db, "startup")
            if report["errors"]:
                logging.getLogger("qstudio").warning("knowledge content has %d validation error(s)", len(report["errors"]))
        except Exception:  # noqa: BLE001 - readiness reports DB problems; Copilot shows an empty index
            logging.getLogger("qstudio").exception("knowledge index sync failed")
        try:
            _sync_providers(db)
        except Exception:  # noqa: BLE001 - readiness reports DB problems
            logging.getLogger("qstudio").exception("provider catalogue sync failed")
        yield
        db.close()

    app = Starlette(routes=routes, middleware=middleware, lifespan=lifespan)
    app.state.settings = settings
    app.state.db = db
    app.state.limiter = RateLimiter()
    return app


def _lazy():
    return create_app()


app = None
if os.environ.get("DATABASE_URL"):
    app = create_app()
