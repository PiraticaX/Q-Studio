"""Small SQLite backend used by the fully local Desktop runtime.

The hosted service continues to use PostgreSQL.  Desktop uses this module so
the application ships one self-contained database file and never starts a
database server.  SQL is normalised at this boundary; route and worker code
still use the same ``Database``/``Tx`` interface.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .pgwire import DatabaseError, IntegrityError, Json

_UUID_DEFAULT = "(lower(hex(randomblob(4))||'-'||hex(randomblob(2))||'-4'||substr(hex(randomblob(2)),2)||'-a'||substr(hex(randomblob(2)),2)||'-'||hex(randomblob(6))))"


def _adapt(value: Any) -> Any:
    if isinstance(value, Json):
        return json.dumps(value.value, separators=(",", ":"), default=str)
    if isinstance(value, (uuid.UUID, dt.datetime, dt.date)):
        return str(value)
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, separators=(",", ":"), default=str)
    if isinstance(value, bool):
        return int(value)
    return value


def _sql(sql: str) -> str:
    """Translate the small PostgreSQL dialect used by application queries."""
    out = re.sub(r"\$([0-9]+)", r"?\1", sql)
    out = re.sub(r"::(?:uuid|text|int|integer|timestamptz|timestamp|jsonb|json|float|float8|boolean|date)\b", "", out, flags=re.I)
    out = re.sub(r"\bnow\(\)", "CURRENT_TIMESTAMP", out, flags=re.I)
    out = re.sub(r"\bcurrent_date\b", "date('now')", out, flags=re.I)
    out = re.sub(r"CURRENT_TIMESTAMP\s*\+\s*interval\s*'([0-9]+)\s+days?'", r"datetime('now','+\1 days')", out, flags=re.I)
    out = re.sub(r"CURRENT_TIMESTAMP\s*\+\s*interval\s*'([0-9]+)\s+hours?'", r"datetime('now','+\1 hours')", out, flags=re.I)
    out = re.sub(r"date_trunc\s*\(\s*'month'\s*,\s*CURRENT_TIMESTAMP\s*\)", "date('now','start of month')", out, flags=re.I)
    out = re.sub(r"date_trunc\s*\(\s*'day'\s*,\s*CURRENT_TIMESTAMP\s*\)", "date('now')", out, flags=re.I)
    out = re.sub(r"\bILIKE\b", "LIKE", out, flags=re.I)
    out = re.sub(r"\s+FOR\s+UPDATE(?:\s+SKIP\s+LOCKED)?", "", out, flags=re.I)
    out = re.sub(r"\bSKIP\s+LOCKED\b", "", out, flags=re.I)
    out = re.sub(r"\bset_config\s*\([^)]*\)", "NULL", out, flags=re.I)
    out = re.sub(r"\bpg_advisory_(?:xact_)?lock\s*\([^)]*\)", "?1", out, flags=re.I)
    out = re.sub(r"\bmake_interval\s*\(\s*secs\s*=>\s*\?([0-9]+)\s*\)", r"printf('%d seconds', ?\1)", out, flags=re.I)
    out = re.sub(r"\bmake_interval\s*\(\s*days\s*=>\s*\?([0-9]+)\s*\)", r"printf('%d days', ?\1)", out, flags=re.I)
    out = re.sub(r"\bjsonb_build_object\s*\([^)]*\)", "'{}'", out, flags=re.I)
    out = re.sub(r"\bjsonb_array_length\s*\(([^)]+)\)", r"json_array_length(\1)", out, flags=re.I)
    out = re.sub(r"\barray_to_string\s*\([^)]*\)", "''", out, flags=re.I)
    out = re.sub(r"\bSET\s+LOCAL\b.*?;", "", out, flags=re.I | re.S)
    # PostgreSQL permits adjacent string literals; SQLite requires one literal.
    while re.search(r"'([^']*)'\s+'([^']*)'", out):
        out = re.sub(r"'([^']*)'\s+'([^']*)'", lambda m: "'" + m.group(1) + m.group(2) + "'", out)
    return out.replace("EXCLUDED.", "excluded.")


class Connection:
    def __init__(self, path: str | Path, application_name: str = "qstudio-desktop"):
        self.path = str(path).removeprefix("sqlite:///")
        self.application_name = application_name
        # Keep individual calls bounded. A busy desktop database must produce a
        # recoverable API error, never freeze the Electron process indefinitely.
        self.db = sqlite3.connect(self.path, timeout=0.25, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA busy_timeout=250")
        self.closed = False
        self.in_transaction = False
        self.user_id: Any = None
        self._lock = threading.RLock()

    def execute(self, statement: str, params: list[Any] | tuple[Any, ...] = ()):
        sql = _sql(statement)
        values = tuple(_adapt(x) for x in params)
        try:
            for attempt in range(4):
                try:
                    with self._lock:
                        cur = self.db.execute(sql, values)
                        rows = cur.fetchall() if cur.description else []
                        cols = [d[0] for d in cur.description] if cur.description else []
                        tag = f"{statement.strip().split()[0].upper()} {cur.rowcount if cur.rowcount >= 0 else 0}"
                        return cols, [tuple(r) for r in rows], tag
                except sqlite3.OperationalError as exc:
                    if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                        raise
                    if attempt == 3:
                        raise DatabaseError("The local database is busy; please retry.", "40001") from exc
                    time.sleep(0.05 * (2 ** attempt))
        except sqlite3.IntegrityError as exc:
            raise IntegrityError(str(exc), "23505") from exc
        except sqlite3.Error as exc:
            raise DatabaseError(str(exc), "XX000") from exc

    def simple(self, statement: str):
        for part in _split_sql(statement):
            if part.strip():
                self.execute(part)

    def close(self):
        if not self.closed:
            self.db.close()
            self.closed = True


def _split_sql(script: str) -> list[str]:
    parts, current, quote = [], [], None
    for ch in script:
        if ch == "'":
            quote = None if quote == "'" else ("'" if quote is None else quote)
        if ch == ";" and quote is None:
            parts.append("".join(current)); current = []
        else:
            current.append(ch)
    if current:
        parts.append("".join(current))
    return parts


class Database:
    def __init__(self, path: str | Path, max_connections: int = 8, application_name: str = "qstudio-desktop"):
        self.path = str(path).removeprefix("sqlite:///")
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._connection = Connection(self.path, application_name)
        self.max = max_connections
        self._slots = threading.BoundedSemaphore(max_connections)

    def _acquire(self, timeout: float = 15.0):
        if not self._slots.acquire(timeout=timeout):
            raise DatabaseError("The local database is handling other work; please retry.", "53300")
        return Connection(self.path, self._connection.application_name)

    def _release(self, c):
        try: c.close()
        finally: self._slots.release()

    def tx(self, user_id: Any = None, *, readonly: bool = False):
        return _Transaction(self, user_id, readonly)

    def ping(self) -> float:
        with self.tx(readonly=True) as tx:
            tx.fetchval("SELECT 1")
        return 0.0

    def close(self):
        self._connection.close()


class _Tx:
    def __init__(self, conn: Connection): self.conn = conn
    def fetch(self, sql, *params):
        cols, rows, _ = self.conn.execute(sql, params)
        def decode(name, value):
            if isinstance(value, str) and value[:1] in "[{" and (name in {
                "entitlements", "settings", "extra", "manifest", "provider_metadata", "config", "details",
                "summary", "payload", "qsir", "snapshot", "runtime", "spec", "environment", "resources",
                "public_fields", "options", "anchor", "context", "raw", "data", "catalogue", "columns",
                "supported_actions", "alternatives", "errors", "scopes", "tags"} or name.endswith("_metadata")):
                try: return json.loads(value)
                except json.JSONDecodeError: pass
            if isinstance(value, str) and (name.endswith("_at") or name in {"created_at", "updated_at"}):
                try:
                    parsed = dt.datetime.fromisoformat(value.replace(" ", "T"))
                    return parsed.replace(tzinfo=dt.timezone.utc) if parsed.tzinfo is None else parsed
                except ValueError: pass
            return value
        return [{name: decode(name, value) for name, value in zip(cols, row)} for row in rows]
    def fetchone(self, sql, *params):
        rows = self.fetch(sql, *params); return rows[0] if rows else None
    def fetchval(self, sql, *params):
        _, rows, _ = self.conn.execute(sql, params); return rows[0][0] if rows else None
    def execute(self, sql, *params):
        _, _, tag = self.conn.execute(sql, params); return int(tag.split()[-1]) if tag.split()[-1].isdigit() else 0


class _Transaction:
    def __init__(self, db, user_id, readonly): self.db, self.user_id, self.readonly = db, user_id, readonly
    def __enter__(self):
        self.conn = self.db._acquire(); self.conn.execute("BEGIN"); self.conn.user_id = self.user_id; return _Tx(self.conn)
    def __exit__(self, typ, value, tb):
        try: self.conn.execute("ROLLBACK" if typ else "COMMIT")
        finally: self.db._release(self.conn)
