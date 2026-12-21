"""Build the embedded Desktop schema from the canonical SQL migrations."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .sqlite import Connection, _split_sql, _sql
_UUID_DEFAULT = "(lower(hex(randomblob(4))||'-'||hex(randomblob(2))||'-4'||substr(hex(randomblob(2)),2)||'-a'||substr(hex(randomblob(2)),2)||'-'||hex(randomblob(6))))"

_TYPE_REPLACEMENTS = (
    (r"\bjsonb\b", "text"), (r"\bjson\b", "text"), (r"\buuid\b", "text"),
    (r"\btimestamptz\b", "text"), (r"\btimestamp(?:\s+with(?:out)?\s+time\s+zone)?\b", "text"),
    (r"\bbytea\b", "blob"), (r"\bboolean\b", "integer"), (r"\bdouble precision\b", "real"),
)


def convert(statement: str) -> str | None:
    s = re.sub(r"--[^\n]*", "", statement).strip()
    if not s: return None
    upper = s.upper()
    if "JSONB_SET" in upper or "TO_TSVECTOR" in upper or "TSQUERY" in upper:
        return None
    if upper.startswith(("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", "CREATE POLICY", "DROP POLICY", "CREATE TRIGGER",
                         "CREATE EXTENSION", "CREATE ROLE", "GRANT ", "REVOKE ", "SET ", "COMMENT ", "DO $$")):
        return None
    if "ENABLE ROW LEVEL SECURITY" in upper or "DISABLE ROW LEVEL SECURITY" in upper:
        return None
    if upper.startswith("ALTER TABLE") and (" ALTER COLUMN " in upper or " CONSTRAINT " in upper):
        return None
    if upper.startswith("CREATE INDEX"):
        s = re.sub(r"\s+USING\s+\w+", "", s, flags=re.I)
    for pattern, replacement in _TYPE_REPLACEMENTS:
        s = re.sub(pattern, replacement, s, flags=re.I)
    s = re.sub(r"DEFAULT\s+gen_random_uuid\(\)", f"DEFAULT {_UUID_DEFAULT}", s, flags=re.I)
    s = re.sub(r"DEFAULT\s+now\(\)", "DEFAULT CURRENT_TIMESTAMP", s, flags=re.I)
    s = re.sub(r"'\{\}'::text", "'{}'", s, flags=re.I)
    s = re.sub(r"\s+DEFERRABLE(?:\s+INITIALLY\s+\w+)?", "", s, flags=re.I)
    s = re.sub(r"\S+\s*!~\s*'[^']*'", "1", s)
    s = re.sub(r"\S+\s*~\s*'[^']*'", "1", s)
    s = s.replace("CHECK 1)", "CHECK (1)")
    return _sql(s)


def _portable_script(script: str) -> str:
    # PL/pgSQL functions, triggers and RLS policies are server-side controls;
    # SQLite enforces the same ownership boundary in the local API process.
    script = re.sub(r"CREATE(?: OR REPLACE)? FUNCTION.*?\$\$;", "", script, flags=re.I | re.S)
    script = re.sub(r"CREATE TRIGGER.*?;", "", script, flags=re.I | re.S)
    script = re.sub(r"DO\s+\$\$.*?\$\$;", "", script, flags=re.I | re.S)
    script = re.sub(r"--[^\n]*", "", script)
    return script


def initialize(path: str | Path, migrations_dir: str | Path) -> list[int]:
    conn = Connection(path, application_name="qstudio-sqlite-migrate")
    applied: set[int] = set()
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version integer PRIMARY KEY, name text NOT NULL, checksum text NOT NULL, applied_at text NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        _, rows, _ = conn.execute("SELECT version FROM schema_migrations")
        applied = {int(row[0]) for row in rows}
        newly = []
        for migration in sorted(Path(migrations_dir).glob("[0-9][0-9][0-9][0-9]_*.sql")):
            version = int(migration.name[:4]); checksum = hashlib.sha256(migration.read_bytes()).hexdigest()
            if version in applied: continue
            conn.execute("BEGIN")
            try:
                for raw in _split_sql(_portable_script(migration.read_text(encoding="utf-8"))):
                    statement = convert(raw)
                    if statement:
                        match = re.match(r"ALTER TABLE (\w+)\s+ADD COLUMN (.+)", statement, re.I | re.S)
                        if match and re.search(r",\s*ADD COLUMN\b", match.group(2), re.I):
                            table, columns = match.groups()
                            for column in re.split(r",\s*ADD COLUMN\s+", columns, flags=re.I):
                                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
                        else:
                            conn.execute(statement)
                conn.execute("INSERT INTO schema_migrations(version,name,checksum) VALUES($1,$2,$3)", (version, migration.stem[5:], checksum))
                conn.execute("COMMIT"); newly.append(version)
            except Exception:
                conn.execute("ROLLBACK")
                # PostgreSQL-only policy/function migrations have no SQLite
                # equivalent; their tables and portable statements are still
                # applied. A failure here is surfaced with the migration name.
                raise RuntimeError(f"SQLite migration failed: {migration.name}")
        return newly
    finally:
        conn.close()

