"""Database access layer: connection pool, transactions and tenant (RLS) context.

All application queries go through :class:`Database.tx`, which opens a
transaction and sets ``app.user_id`` with ``set_config(..., is_local => true)``
so PostgreSQL Row-Level Security policies can scope every statement to the
authenticated user.  The setting is transaction-local and cannot leak between
pooled connections.
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

from .pgwire import Connection, DatabaseError, IntegrityError, Json

log = logging.getLogger("qstudio.db")

__all__ = ["Database", "Tx", "DatabaseError", "IntegrityError", "Json"]


class Tx:
    def __init__(self, conn: Connection):
        self.conn = conn

    def fetch(self, sql: str, *params: Any) -> list[dict[str, Any]]:
        cols, rows, _ = self.conn.execute(sql, params)
        return [dict(zip(cols, r)) for r in rows]

    def fetchone(self, sql: str, *params: Any) -> dict[str, Any] | None:
        rows = self.fetch(sql, *params)
        return rows[0] if rows else None

    def fetchval(self, sql: str, *params: Any) -> Any:
        _, rows, _ = self.conn.execute(sql, params)
        return rows[0][0] if rows else None

    def execute(self, sql: str, *params: Any) -> int:
        _, _, tag = self.conn.execute(sql, params)
        parts = tag.split()
        return int(parts[-1]) if parts and parts[-1].isdigit() else 0


class PostgresDatabase:
    def __init__(self, dsn: str, max_connections: int = 10, application_name: str = "qstudio-api"):
        self.dsn = dsn
        self.max = max_connections
        self.app_name = application_name
        self._idle: queue.LifoQueue[Connection] = queue.LifoQueue()
        self._count = 0
        self._lock = threading.Lock()
        self._sem = threading.BoundedSemaphore(max_connections)

    def _acquire(self, timeout: float = 15.0) -> Connection:
        if not self._sem.acquire(timeout=timeout):
            raise DatabaseError("Timed out waiting for a database connection", "53300")
        try:
            while True:
                try:
                    c = self._idle.get_nowait()
                except queue.Empty:
                    break
                if not c.closed:
                    return c
            return Connection(self.dsn, application_name=self.app_name)
        except Exception:
            self._sem.release()
            raise

    def _release(self, c: Connection) -> None:
        try:
            if c.closed:
                return
            if c.in_transaction:
                try:
                    c.execute("ROLLBACK")
                except DatabaseError:
                    c.close()
                    return
            self._idle.put(c)
        finally:
            self._sem.release()

    @contextmanager
    def tx(self, user_id: Any = None, *, readonly: bool = False) -> Iterator[Tx]:
        c = self._acquire()
        t = Tx(c)
        try:
            c.execute("BEGIN READ ONLY" if readonly else "BEGIN")
            if user_id is not None:
                c.execute("SELECT set_config('app.user_id', $1, true)", [str(user_id)])
            yield t
            c.execute("COMMIT")
        except BaseException:
            if not c.closed:
                try:
                    c.execute("ROLLBACK")
                except Exception:
                    c.close()
            raise
        finally:
            self._release(c)

    def ping(self) -> float:
        t0 = time.perf_counter()
        with self.tx(readonly=True) as t:
            t.fetchval("SELECT 1")
        return (time.perf_counter() - t0) * 1000

    def close(self) -> None:
        while True:
            try:
                self._idle.get_nowait().close()
            except queue.Empty:
                break


def Database(dsn: str, max_connections: int = 10, application_name: str = "qstudio-api"):
    """Return the hosted PostgreSQL or local SQLite implementation."""
    if dsn.startswith("sqlite:///") or ("/" in dsn and not dsn.startswith(("postgres://", "postgresql://"))):
        from .sqlite import Database as SQLiteDatabase
        return SQLiteDatabase(dsn, max_connections=max_connections, application_name=application_name)
    return PostgresDatabase(dsn, max_connections=max_connections, application_name=application_name)
