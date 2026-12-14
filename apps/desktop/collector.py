"""Optional ASGI collector. Terminate HTTPS and rate-limit at the reverse proxy."""
import datetime as dt
import hmac
import json
import os
import re
import sqlite3
import uuid
from contextlib import closing

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

FIELDS = {"schema_version", "event", "installation_id", "platform", "app_version", "day"}


def create_collector(filename, admin_token, today=lambda: dt.datetime.now(dt.timezone.utc).date()):
    if len(admin_token) < 32:
        raise ValueError("Configure a strong collector report token")

    def connect():
        connection = sqlite3.connect(filename, timeout=3)
        connection.execute("""CREATE TABLE IF NOT EXISTS opens (
            id TEXT, day TEXT, version TEXT, platform TEXT, PRIMARY KEY(id, day))""")
        return connection

    def prune(connection):
        connection.execute("DELETE FROM opens WHERE day < ?", ((today() - dt.timedelta(days=89)).isoformat(),))

    async def event(request):
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            return JSONResponse({"error": "content_type"}, 415)
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > 512:
                return JSONResponse({"error": "size"}, 413)
            raw.extend(part)
        try:
            body = json.loads(raw)
            if (not isinstance(body, dict) or set(body) != FIELDS or type(body["schema_version"]) is not int
                    or body["schema_version"] != 1 or body["event"] != "app_open"
                    or body["platform"] not in ("macos", "windows")
                    or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.-]+)?", body["app_version"])):
                raise ValueError
            identity = uuid.UUID(body["installation_id"])
            day = dt.date.fromisoformat(body["day"])
            if identity.version != 4 or str(identity) != body["installation_id"] or day != today():
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            return JSONResponse({"error": "invalid_event"}, 422)
        with closing(connect()) as conn, conn:
            prune(conn)
            conn.execute("INSERT OR IGNORE INTO opens VALUES (?,?,?,?)",
                         (str(identity), day.isoformat(), body["app_version"], body["platform"]))
        return JSONResponse({"ok": True})

    async def report(request):
        if not hmac.compare_digest(request.headers.get("authorization", "").encode(),
                                   f"Bearer {admin_token}".encode()):
            return JSONResponse({"error": "unauthorized"}, 401)
        with closing(connect()) as conn, conn:
            prune(conn)
            end = today()
            daily = conn.execute("SELECT count(*) FROM opens WHERE day = ?", (end.isoformat(),)).fetchone()[0]
            monthly = conn.execute("SELECT count(DISTINCT id) FROM opens WHERE day BETWEEN ? AND ?",
                                   ((end - dt.timedelta(days=29)).isoformat(), end.isoformat())).fetchone()[0]
        return JSONResponse({"daily_active_installations": daily, "trailing_30_days": monthly},
                            headers={"Cache-Control": "no-store"})

    return Starlette(routes=[Route("/events", event, methods=["POST"]), Route("/report", report)])


def app():
    return create_collector(os.environ["QSTUDIO_METRICS_DB"], os.environ["QSTUDIO_METRICS_REPORT_TOKEN"])
