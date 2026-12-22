"""Thin request-handling layer on top of Starlette.

Handlers are plain synchronous functions ``fn(ctx) -> dict | list | Response``.
The ``@api`` decorator wraps them so that, per request:

1. the body is read and validated against a Pydantic model,
2. the caller is authenticated (session cookie or ``Authorization: Bearer`` API key),
3. CSRF is enforced for cookie-authenticated state-changing requests,
4. the handler runs in a worker thread (database access is blocking),
5. errors are converted into a stable JSON envelope with a diagnostic id.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import decimal
import json
import logging
import time
import uuid
from typing import Any, Callable

from pydantic import BaseModel, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .config import Settings
from .db import Database, DatabaseError, IntegrityError
from .security import token_hash

log = logging.getLogger("qstudio.api")

ROUTES: list[Route] = []
# Route metadata for the generated API reference (scripts/gen_api_reference.py).
ROUTE_META: list[dict] = []
SESSION_COOKIE = "qs_session"
CSRF_COOKIE = "qs_csrf"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def not_found(what: str = "Resource") -> ApiError:
    return ApiError(404, "not_found", f"{what} not found")


def forbidden(msg: str = "You do not have permission to perform this action") -> ApiError:
    return ApiError(403, "forbidden", msg)


def _default(o: Any) -> Any:
    if isinstance(o, (dt.datetime, dt.date)):
        return o.isoformat()
    if isinstance(o, uuid.UUID):
        return str(o)
    if isinstance(o, decimal.Decimal):
        return float(o)
    if isinstance(o, (bytes, bytearray, memoryview)):
        return None  # never serialise binary (e.g. ciphertext) to clients
    if dataclasses.is_dataclass(o):
        return dataclasses.asdict(o)  # type: ignore[arg-type]
    if isinstance(o, BaseModel):
        return o.model_dump()
    raise TypeError(f"Not JSON serialisable: {type(o).__name__}")


def dumps(o: Any) -> bytes:
    return json.dumps(o, default=_default, separators=(",", ":"), ensure_ascii=False).encode()


class JSON(JSONResponse):
    def render(self, content: Any) -> bytes:
        return dumps(content)


@dataclasses.dataclass
class Ctx:
    request: Request
    settings: Settings
    db: Database
    user: dict | None
    session: dict | None
    auth_method: str | None
    body: Any
    params: dict[str, str]
    query: dict[str, str]
    request_id: str
    ip: str
    user_agent: str
    api_key_scopes: list[str] | None = None
    raw_body: bytes = b""
    response_cookies: list[tuple[str, str, dict]] = dataclasses.field(default_factory=list)

    @property
    def user_id(self) -> uuid.UUID:
        assert self.user is not None
        return self.user["id"]

    def tx(self, *, readonly: bool = False):
        return self.db.tx(self.user["id"] if self.user else None, readonly=readonly)

    def set_cookie(self, name: str, value: str, **kw: Any) -> None:
        self.response_cookies.append((name, value, kw))

    def uuid_param(self, name: str) -> uuid.UUID:
        try:
            return uuid.UUID(self.params[name])
        except (KeyError, ValueError):
            raise ApiError(404, "not_found", f"Invalid {name}")

    def q_int(self, name: str, default: int, lo: int = 1, hi: int = 200) -> int:
        try:
            v = int(self.query.get(name, default))
        except ValueError:
            raise ApiError(400, "invalid_query", f"'{name}' must be an integer")
        return max(lo, min(hi, v))


def client_ip(request: Request, settings: Settings) -> str:
    if settings.trust_proxy:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _authenticate(db: Database, request: Request) -> tuple[dict | None, dict | None, str | None, list[str] | None]:
    authz = request.headers.get("authorization", "")
    if authz.lower().startswith("bearer "):
        key = authz[7:].strip()
        with db.tx() as t:
            row = t.fetchone("""SELECT k.id AS key_id, k.scopes, u.* FROM api_keys k JOIN users u ON u.id = k.user_id
                                WHERE k.key_hash = $1 AND k.revoked_at IS NULL
                                  AND (k.expires_at IS NULL OR k.expires_at > now())""", token_hash(key))
            if row is None:
                raise ApiError(401, "invalid_api_key", "API key is invalid, expired or revoked")
            t.execute("UPDATE api_keys SET last_used_at = now() WHERE id = $1", row["key_id"])
        scopes = row.pop("scopes")
        row.pop("key_id")
        return row, None, "api_key", scopes
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None, None, None, None
    with db.tx() as t:
        row = t.fetchone("""SELECT s.id AS session_id, s.csrf_token, s.expires_at AS session_expires_at,
                                   s.last_seen_at, u.*
                            FROM sessions s JOIN users u ON u.id = s.user_id
                            WHERE s.token_hash = $1 AND s.revoked_at IS NULL AND s.expires_at > now()""",
                         token_hash(token))
        if row is None:
            return None, None, None, None
        if (dt.datetime.now(dt.timezone.utc) - row["last_seen_at"]).total_seconds() > 60:
            t.execute("UPDATE sessions SET last_seen_at = now() WHERE id = $1", row["session_id"])
    session = {"id": row.pop("session_id"), "csrf_token": row.pop("csrf_token"),
               "expires_at": row.pop("session_expires_at"), "last_seen_at": row.pop("last_seen_at")}
    return row, session, "session", None


def api(method: str, path: str, *, auth: str = "user", body: type[BaseModel] | None = None,
        csrf: bool = True, scope: str | None = None, rate: str = "default", allow_unverified: bool = False):
    """Register an API handler.

    auth: "user" (authenticated active user), "optional", or "none".
    """

    def deco(fn: Callable[[Ctx], Any]):
        async def endpoint(request: Request) -> Response:
            app = request.app
            settings: Settings = app.state.settings
            db: Database = app.state.db
            rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
            started = time.perf_counter()
            ip = client_ip(request, settings)
            try:
                app.state.limiter.check(f"{rate}:{ip}", settings.auth_rate_limit_per_minute
                                        if rate == "auth" else settings.rate_limit_per_minute)
                raw = await request.body()
                if len(raw) > settings.max_upload_bytes:
                    raise ApiError(413, "payload_too_large", "Request body too large")
                parsed: Any = None
                if body is not None:
                    try:
                        data = json.loads(raw or b"{}")
                    except json.JSONDecodeError:
                        raise ApiError(400, "invalid_json", "Request body is not valid JSON")
                    try:
                        parsed = body.model_validate(data)
                    except ValidationError as exc:
                        raise ApiError(422, "validation_error", "Request validation failed",
                                       [{"field": ".".join(str(x) for x in e["loc"]), "message": e["msg"]}
                                        for e in exc.errors()])
                user, session, method_, scopes = (None, None, None, None)
                if auth != "none":
                    user, session, method_, scopes = await run_in_threadpool(_authenticate, db, request)
                    if auth == "user":
                        if user is None:
                            raise ApiError(401, "unauthenticated", "Sign in to continue")
                        if user["status"] == "unverified" and not allow_unverified:
                            raise ApiError(403, "email_unverified", "Verify your email address to continue")
                        if user["status"] not in ("active", "unverified"):
                            raise ApiError(403, "account_inactive", f"Account is {user['status']}")
                    if scope and method_ == "api_key" and scopes is not None and scope not in scopes and "*" not in scopes:
                        raise ApiError(403, "insufficient_scope", f"API key lacks scope '{scope}'")
                    if (csrf and method_ == "session" and request.method not in SAFE_METHODS):
                        sent = request.headers.get("x-csrf-token", "")
                        if not session or not sent or sent != session["csrf_token"]:
                            raise ApiError(403, "csrf_failed", "Missing or invalid CSRF token")
                ctx = Ctx(request=request, settings=settings, db=db, user=user, session=session,
                          auth_method=method_, body=parsed, params=dict(request.path_params),
                          query=dict(request.query_params), request_id=rid, ip=ip,
                          user_agent=request.headers.get("user-agent", "")[:400], api_key_scopes=scopes, raw_body=raw)
                result = fn(ctx) if getattr(fn, "_async", False) else await run_in_threadpool(fn, ctx)
                if hasattr(result, "__await__"):
                    result = await result
                resp = result if isinstance(result, Response) else JSON(result)
                for name, value, kw in ctx.response_cookies:
                    if value == "":
                        resp.delete_cookie(name, path=kw.get("path", "/"))
                    else:
                        resp.set_cookie(name, value, **kw)
            except ApiError as e:
                resp = JSON({"error": {"code": e.code, "message": e.message, "details": e.details,
                                       "diagnostic_id": rid}}, status_code=e.status)
                if e.status == 429:
                    resp.headers["Retry-After"] = "60"
            except IntegrityError as e:
                code = "conflict"
                msg = "The request conflicts with existing data"
                if e.constraint and e.constraint.endswith("_uq"):
                    msg = "An item with this name already exists"
                resp = JSON({"error": {"code": code, "message": msg, "details": {"constraint": e.constraint},
                                       "diagnostic_id": rid}}, status_code=409)
            except DatabaseError as e:
                if e.sqlstate == "42501":
                    resp = JSON({"error": {"code": "forbidden", "message": "Access denied by tenant policy",
                                           "diagnostic_id": rid}}, status_code=403)
                elif e.sqlstate in {"40001", "53300", "08003", "08006"}:
                    resp = JSON({"error": {"code": "database_busy", "message": str(e) or "The local database is busy; please retry.",
                                           "diagnostic_id": rid}}, status_code=503)
                else:
                    log.exception("database error rid=%s sqlstate=%s", rid, e.sqlstate)
                    resp = JSON({"error": {"code": "database_error", "message": "A database error occurred",
                                           "diagnostic_id": rid}}, status_code=500)
            except Exception:
                log.exception("unhandled error rid=%s", rid)
                resp = JSON({"error": {"code": "internal_error", "message": "An unexpected error occurred",
                                       "diagnostic_id": rid}}, status_code=500)
            resp.headers["X-Request-Id"] = rid
            log.info("%s %s %s %.1fms rid=%s", request.method, request.url.path, resp.status_code,
                     (time.perf_counter() - started) * 1000, rid)
            return resp

        endpoint.__name__ = fn.__name__
        ROUTES.append(Route(path, endpoint, methods=[method]))
        ROUTE_META.append({"method": method, "path": path, "auth": auth, "body": body, "csrf": csrf,
                           "scope": scope, "rate": rate, "allow_unverified": allow_unverified,
                           "doc": (fn.__doc__ or "").strip(), "module": fn.__module__, "name": fn.__name__})
        return fn

    return deco


def async_handler(fn):
    """Mark a handler that returns an awaitable / streaming response (runs on the event loop)."""
    fn._async = True
    return fn
