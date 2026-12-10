"""Versioned SQL migration runner.

Usage (run as the schema owner role, e.g. qstudio_owner):

    python -m qstudio_api.db.migrate up        # apply pending migrations
    python -m qstudio_api.db.migrate status    # list applied / pending
    python -m qstudio_api.db.migrate verify    # check RLS, grants and roles

Migrations live in database/migrations/NNNN_name.sql and are applied in order,
each in its own transaction.  The SHA-256 of every applied file is recorded;
editing an applied migration is detected and refused.
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
from pathlib import Path

from .pgwire import Connection

DEFAULT_DIR = Path(__file__).resolve().parents[4] / "database" / "migrations"


def migrations_dir() -> Path:
    return Path(os.environ.get("QSTUDIO_MIGRATIONS_DIR", DEFAULT_DIR))


def _files() -> list[tuple[int, str, Path]]:
    out = []
    for p in sorted(migrations_dir().glob("*.sql")):
        m = re.match(r"(\d{4})_(.+)\.sql$", p.name)
        if m:
            out.append((int(m.group(1)), m.group(2), p))
    return out


def _ensure_table(c: Connection) -> None:
    c.simple("""CREATE TABLE IF NOT EXISTS schema_migrations (
                  version integer PRIMARY KEY, name text NOT NULL, checksum text NOT NULL,
                  applied_at timestamptz NOT NULL DEFAULT now())""")


def applied(c: Connection) -> dict[int, tuple[str, str]]:
    _ensure_table(c)
    _, rows, _ = c.execute("SELECT version, name, checksum FROM schema_migrations ORDER BY version")
    return {r[0]: (r[1], r[2]) for r in rows}


def up(dsn: str, verbose: bool = True) -> list[int]:
    c = Connection(dsn, application_name="qstudio-migrate")
    try:
        # Keep ownership across the individual migration transactions. Closing
        # the dedicated connection releases the lock, including on failure.
        c.simple("SET lock_timeout = '60s'")
        c.simple("SELECT pg_advisory_lock(1371194441)")
        done = applied(c)
        newly = []
        for version, name, path in _files():
            sql = path.read_text()
            checksum = hashlib.sha256(sql.encode()).hexdigest()
            if version in done:
                if done[version][1] != checksum:
                    raise SystemExit(f"Migration {version:04d}_{name} was modified after being applied "
                                     f"(checksum mismatch). Create a new migration instead.")
                continue
            if verbose:
                print(f"applying {path.name} …", flush=True)
            c.simple("BEGIN;\n" + sql + "\n;INSERT INTO schema_migrations (version, name, checksum) VALUES "
                     f"({version}, '{name}', '{checksum}');\nCOMMIT;")
            newly.append(version)
        if verbose:
            print(f"{len(newly)} migration(s) applied; schema at version {max([*done, *newly], default=0)}")
        return newly
    finally:
        c.close()


def status(dsn: str) -> None:
    c = Connection(dsn, application_name="qstudio-migrate")
    try:
        done = applied(c)
        for version, name, _ in _files():
            print(f"{version:04d} {name:40s} {'applied' if version in done else 'PENDING'}")
    finally:
        c.close()


def verify(dsn: str) -> bool:
    c = Connection(dsn, application_name="qstudio-migrate")
    ok = True
    try:
        _, rows, _ = c.execute("""SELECT c.relname, c.relrowsecurity FROM pg_class c JOIN pg_namespace n
                                   ON n.oid = c.relnamespace WHERE n.nspname='public' AND c.relkind='r'
                                   ORDER BY 1""")
        tenant = {"organisations", "organisation_members", "workspaces", "workspace_members", "invitations",
                  "projects", "project_members", "project_files", "project_versions", "circuits", "circuit_versions",
                  "experiments", "execution_jobs", "job_events", "execution_results", "execution_logs",
                  "visualisations", "datasets", "comments", "project_activity", "copilot_messages",
                  "provider_credentials", "backend_configurations", "notifications", "audit_logs",
                  "subscriptions", "invoices", "usage_records",
                  # v1.1 (0008)
                  "result_collection_attempts", "provider_backend_snapshots", "provider_rate_cards",
                  "cost_estimates", "budgets",
                  # v1.1 (0009)
                  "knowledge_copilot_feedback"}
        for name, rls in rows:
            if name in tenant and not rls:
                print(f"FAIL  RLS disabled on tenant table {name}")
                ok = False
        print(f"checked {len(rows)} tables; RLS enabled on {sum(1 for _, r in rows if r)}")
        _, roles, _ = c.execute("SELECT rolname, rolbypassrls, rolsuper FROM pg_roles WHERE rolname LIKE 'qstudio_%'")
        for r in roles:
            print(f"role {r[0]:16s} bypassrls={r[1]} superuser={r[2]}")
            if r[0] in ("qstudio_app", "qstudio_worker") and (r[1] or r[2]):
                print(f"FAIL  {r[0]} must not bypass RLS (worker access is granted by policies, migration 0007)")
                ok = False
        print("OK" if ok else "VERIFY FAILED")
        return ok
    finally:
        c.close()


def main(argv: list[str]) -> int:
    dsn = os.environ.get("MIGRATION_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not dsn:
        print("Set MIGRATION_DATABASE_URL (schema owner) or DATABASE_URL", file=sys.stderr)
        return 2
    cmd = argv[1] if len(argv) > 1 else "up"
    if cmd == "up":
        up(dsn)
    elif cmd == "status":
        status(dsn)
    elif cmd == "verify":
        return 0 if verify(dsn) else 1
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
