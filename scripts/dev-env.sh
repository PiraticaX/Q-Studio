#!/usr/bin/env bash
# Source this file: `source scripts/dev-env.sh` — loads .env and sets PYTHONPATH for the monorepo.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
set -a; [ -f "$ROOT/.env" ] && . "$ROOT/.env"; set +a
export PYTHONPATH="$ROOT/packages/quantum-core:$ROOT/apps/api:$ROOT/apps/worker${PYTHONPATH:+:$PYTHONPATH}"
