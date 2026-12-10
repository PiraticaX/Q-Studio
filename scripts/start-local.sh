#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/dev-env.sh
if [[ -d /opt/homebrew/opt/node@22/bin ]]; then
  export PATH="/opt/homebrew/opt/node@22/bin:$PATH"
fi
if [[ "${QSTUDIO_ENV:-development}" != development ]]; then
  echo "make dev requires QSTUDIO_ENV=development." >&2
  exit 1
fi
python_bin="${QSTUDIO_PYTHON:-$PWD/.venv/bin/python}"
"$python_bin" -m qstudio_api.knowledge --check >/dev/null
"$python_bin" - <<'PY'
import os
from qstudio_api.db import Database
from qstudio_api.db.migrate import _files

db = Database(os.environ["DATABASE_URL"])
try:
    with db.tx(readonly=True) as tx:
        actual = tx.fetchval("SELECT max(version) FROM schema_migrations")
    if actual != max(version for version, _, _ in _files()):
        raise SystemExit("Schema mismatch. Apply the local migrations before starting Q-Studio.")
except Exception:
    raise SystemExit("Database check failed. Check local PostgreSQL, credentials and migrations.") from None
finally:
    db.close()
PY
npm --prefix apps/web run build
api_pid=""
worker_pid=""
cleanup() {
  if [[ -n "$worker_pid" ]]; then kill "$worker_pid" 2>/dev/null || true; fi
  if [[ -n "$api_pid" ]]; then kill "$api_pid" 2>/dev/null || true; fi
  wait || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM
"$python_bin" -m uvicorn qstudio_api.app:app --host 127.0.0.1 --port 8000 &
api_pid=$!
"$python_bin" -m qstudio_worker.main &
worker_pid=$!
echo "Q-Studio local URL http://127.0.0.1:8000 • API and worker logs appear in this terminal."
while kill -0 "$api_pid" && kill -0 "$worker_pid"; do sleep 1; done
echo "A local service stopped. Check the logs above." >&2
exit 1
