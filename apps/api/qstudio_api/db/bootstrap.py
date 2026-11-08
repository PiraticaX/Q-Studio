"""Idempotent database bootstrap: roles + database (equivalent to database/bootstrap/*.sql).

Used by the one-off `db-bootstrap` ECS task on Amazon RDS, where it runs with the RDS master
credentials (managed by RDS in Secrets Manager):

    MASTER_DATABASE_URL=postgresql://<master>:<pw>@<rds-endpoint>:5432/postgres?sslmode=require \
    QSTUDIO_DB_OWNER_PASSWORD=... QSTUDIO_DB_APP_PASSWORD=... QSTUDIO_DB_WORKER_PASSWORD=... \
    python -m qstudio_api.db.bootstrap

None of the roles bypass row-level security; the worker's cross-tenant access is granted by
policies in migration 0007, which works on RDS (where BYPASSRLS cannot be granted).
"""
from __future__ import annotations

import os
import re
import sys

from .pgwire import Connection


def _lit(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def main() -> int:
    master = os.environ["MASTER_DATABASE_URL"]
    dbname = os.environ.get("QSTUDIO_DB_NAME", "qstudio")
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", dbname):
        raise SystemExit("invalid QSTUDIO_DB_NAME")
    pw = {r: os.environ[f"QSTUDIO_DB_{r.upper()}_PASSWORD"] for r in ("owner", "app", "worker")}
    c = Connection(master, application_name="qstudio-bootstrap")
    me = c.execute("SELECT current_user")[1][0][0]
    for role in ("owner", "app", "worker"):
        name = f"qstudio_{role}"
        exists = c.execute("SELECT 1 FROM pg_roles WHERE rolname = $1", [name])[1]
        verb = "ALTER" if exists else "CREATE"
        c.simple(f"{verb} ROLE {name} LOGIN PASSWORD {_lit(pw[role])} NOCREATEDB NOCREATEROLE")
        print(f"{'altered' if exists else 'created'} role {name}")
    c.simple(f"GRANT qstudio_owner TO {me}")  # lets a non-superuser master create a database owned by it
    if not c.execute("SELECT 1 FROM pg_database WHERE datname = $1", [dbname])[1]:
        c.simple(f"CREATE DATABASE {dbname} OWNER qstudio_owner ENCODING 'UTF8'")
        print(f"created database {dbname}")
    c.close()
    target = re.sub(r"/[^/?]*(\?|$)", f"/{dbname}\\1", master, count=1)
    d = Connection(target, application_name="qstudio-bootstrap")
    d.simple(f"""ALTER SCHEMA public OWNER TO qstudio_owner;
                 REVOKE ALL ON SCHEMA public FROM PUBLIC;
                 REVOKE ALL ON DATABASE {dbname} FROM PUBLIC;
                 GRANT CONNECT ON DATABASE {dbname} TO qstudio_app, qstudio_worker;""")
    d.close()
    print("bootstrap complete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
