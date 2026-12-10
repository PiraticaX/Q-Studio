# Development guide

## 1. Toolchain

| Tool | Version used | Notes |
|---|---|---|
| Python | 3.13 | API, worker, quantum core, tests |
| PostgreSQL | 16 | Row-level security is required; any 14+ should work but 16 is what is tested |
| Node.js | 22 | Web build only (esbuild); nothing runs on Node at runtime |
| Chromium | via Playwright 1.63 | Browser acceptance test |

Python dependencies are pinned exactly in `apps/api/requirements.txt`, which the worker also uses, and in `requirements-dev.txt`. The optional framework SDKs for "run natively" and hardware adapters are listed in `apps/worker/requirements-frameworks.txt`. Those pins have **not** been installed or tested yet; see BUILD_STATUS.

## 2. First-time setup

```bash
git clone <repo> q-studio && cd q-studio
python3 -m venv .venv && source .venv/bin/activate
pip install -r apps/api/requirements.txt -r requirements-dev.txt
python -m playwright install chromium          # only for the e2e test
(cd apps/web && npm install)

cp .env.example .env
python3 -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"   # → QSTUDIO_SECRET_KEY
# choose three different passwords for the owner/app/worker roles and put them in the three URLs in .env
```

Then set up the database ([DATABASE_SETUP.md](DATABASE_SETUP.md)):

```bash
source scripts/dev-env.sh
OWNER_PW='<owner>' APP_PW='<app>' WORKER_PW='<worker>' \
  make bootstrap-db ADMIN_DATABASE_URL='postgresql://postgres:<superuser-pw>@127.0.0.1:5432/postgres'
make migrate migrate-verify
```

## 3. Running

```bash
source scripts/dev-env.sh   # every new shell
make web                    # builds apps/web/dist (served by the API at /)
make api                    # http://127.0.0.1:8000
make worker                 # separate terminal; without it jobs stay "queued"
make web-watch              # optional: rebuild the SPA on change (refresh the browser)
```

The API serves the built SPA and `/brand/*`, so one origin is enough in development. In AWS, nginx serves the web container and the ALB routes `/api/*` to the API.

Development conveniences, all disabled when `QSTUDIO_ENV=production`:
- `QSTUDIO_EMAIL_BACKEND=console` writes emails to `var/outbox/*.json`.
- `GET /api/v1/dev/outbox?to=<email>` returns those emails; the test suite and the seeder use it.
- `QSTUDIO_STORAGE_BACKEND=local` stores objects under `var/objects/`.

## 4. Repository conventions

* **Colours** come only from `packages/design-system/tokens.json`. After changing it, run `node scripts/gen_tokens.mjs`; this regenerates `apps/web/src/styles/tokens.css` and is also part of `npm run build`. Charts read their series, sequential and diverging palettes through `apps/web/src/viz/theme.ts`, which reads CSS variables. Server-rendered images (`services/render.py`) read `tokens.json` directly. Do not introduce library default palettes or rainbow colour maps. The one exception is syntax-highlighting colours in the code editor.
* **Brand files** live in `brand/`. Regenerate sizes only with `python3 scripts/brand_assets.py`.
* **Database changes** go in a *new* file `database/migrations/NNNN_description.sql`. Applied migrations are checksum-protected, and editing one makes `migrate up` refuse to run.
* **Every tenant table** gets RLS policies in the same migration that creates it. Add it to the `tenant` set in `qstudio_api/db/migrate.py` so `migrate verify` checks it.
* **No secrets in code or the frontend.** Server configuration is read in `qstudio_api/config.py`. The web bundle has no build-time environment variables at all.
* **Honest results.** Never derive a statevector/Bloch view from measured counts. Every conversion must return a fidelity label and diagnostics. Unimplemented provider features must report `unsupported` / `not_implemented`, not fake success.

## 5. Code map

```
apps/api/qstudio_api/
  app.py            create_app(): middleware (security headers, CSP), routes, SPA, lifespan
  config.py         Settings from environment
  http.py           @api decorator: auth, CSRF, scopes, rate limit, validation, error mapping
  security.py       scrypt passwords, tokens, API keys, TOTP, AES-GCM SecretBox
  db/               pgwire driver, pool + tx(user_id) (sets app.user_id for RLS), migrate, bootstrap
  services/         access (RBAC), events (audit/activity/notify), email, storage, billing, render, templates
  routes/           auth, account, tenancy, projects, circuits, jobs, studio, platform
apps/worker/qstudio_worker/
  main.py           claim loop (FOR UPDATE SKIP LOCKED), stale recovery, provider polling
  sandbox.py        subprocess isolation + rlimits + uid drop
  runner.py         code executed inside the sandbox
packages/quantum-core/qstudio_quantum/
  gates.py qsir.py simulator.py generators.py algorithms.py execute.py
  parsers/          openqasm.py, pystatic.py (safe static evaluator), python_frontends.py
  providers/        capability model + local / IBM / Braket adapters
apps/web/src/
  lib/              api client (CSRF), router, session context
  components/       ui primitives, CodeEditor
  circuit/          client circuit model + SVG renderer
  viz/              theme, charts (D3), quantum views (Bloch, Q-sphere, …)
  pages/public/     landing, features, pricing, docs, contact, auth flows
  pages/app/        shell, dashboard, projects, IDE, designer, results, labs, admin, settings
```

## 6. Common tasks

**Add a gate.** Add it to `GATES` in `gates.py` with its matrix, family and parameter names. Map it in the parsers (`QASM_ALIASES`, the framework method tables in `python_frontends.py`) and in each generator in `generators.py`. Add it to `PALETTE` in `apps/web/src/circuit/model.ts`. Add a matrix test and a round-trip test in `tests/quantum/test_conversion.py`.

**Add an API route.** Write a function decorated with `@api(method, path, body=Model, scope=...)` in the relevant `routes/*.py`. Use `with ctx.tx() as t:` so RLS applies. Check permissions with `services/access.py`. Write an audit event for security-relevant changes. Then regenerate the reference:

```bash
PYTHONPATH=packages/quantum-core:apps/api python3 scripts/gen_api_reference.py > API_REFERENCE.md
```

**Add a provider.** Subclass `ProviderAdapter` in `providers/__init__.py` and implement `info`, `validate_credentials(creds)`, `list_backends(creds)`, `submit(creds, backend, circuit, shots, options)`, `status(creds, provider_job_id)` and `cancel(...)`. Declare honest `Capabilities` and set `ProviderInfo.support` (`native`, `adapter`, or `unsupported`). The worker calls it from `process_provider`. List the connection fields in `ProviderInfo.credential_fields` so the UI renders the connection form. Credentials are stored with `SecretBox` and never returned to the client.

**Add an algorithm.** Add an `Algorithm` entry to `LIBRARY` in `algorithms.py`. It needs parameters with bounds, a `build(params)` returning a `Circuit`, explanation, maths (KaTeX), scope and limitations. Add a correctness test in `tests/quantum/test_algorithms.py`.

## 7. Testing

```bash
make test               # tests/quantum + tests/worker (no DB)
make test-integration   # tests/api (needs TEST_ADMIN_DATABASE_URL superuser DSN)
make e2e                # builds the web app, runs the Chromium journey; screenshots → test-results/e2e
make test-all
```

To reuse existing role passwords instead of creating roles, set `QSTUDIO_TEST_ROLE_PASSWORDS="owner:<pw>,app:<pw>,worker:<pw>"`. This is useful when the roles already exist cluster-wide. Every test database is dropped afterwards.

Typecheck the web app with `make typecheck`. It needs `@types/react` from `npm install`.

Provider tests never reach a real provider. `tests/fixtures/provider_fakes.py` serves recorded-shape IBM REST and Braket/S3 payloads from `tests/fixtures/providers/`; contract tests use them directly (`tests/quantum/test_provider_contracts.py`), and hardware lifecycle tests drive the real worker functions in-process (`tests/api/test_hardware_execution.py`). The background test worker runs with `QSTUDIO_WORKER_ROLES=simulation`, and the API process loads the fakes via `QSTUDIO_TEST_PROVIDER_FAKES` (honoured only in `QSTUDIO_ENV=test`).

Knowledge Copilot content lives in `knowledge/`; validate with `python -m qstudio_api.knowledge --check` and see docs/KNOWLEDGE_AUTHORING.md. `tests/knowledge` (no DB) checks content, intents and the absence of network/model clients; `tests/api/test_knowledge_copilot.py` and `tests/e2e/test_knowledge_copilot_e2e.py` cover the API, tenancy and the browser journey.

To add a provider: implement `ProviderAdapter` (including `fetch_result` returning `contract.hardware_result(...)`), keep network access behind an injectable transport, add fixtures and contract tests, and leave `verified_live=False` until a live smoke test passes. See docs/HARDWARE_PROVIDERS.md.

## 8. Debugging

* Every API response carries `X-Request-Id`. Server logs print `rid=<id>`, and error bodies include the same value as `diagnostic_id`.
* Worker logs show job claims, sandbox outcomes, CPU time and memory peak per job.
* Job logs are stored per job: `GET /api/v1/jobs/{id}/logs`, the IDE's Logs tab, or the SSE stream.
* `python -m qstudio_api.db.migrate status|verify` checks schema state and RLS posture.

## 9. Starting the local stack from VS Code

From the repository root, run `make dev` after installing the documented dependencies and configuring the development database. This checks database compatibility, validates the knowledge corpus, rebuilds the web app and starts the API and worker in one terminal. Stop the stack with Ctrl+C. Restart it after frontend changes to serve the latest build. Stop independently started local services first to free port 8000.

For pending migrations, open Bash, run `source scripts/dev-env.sh`, then `.venv/bin/python -m qstudio_api.db.migrate up` and `.venv/bin/python -m qstudio_api.db.migrate verify` against the intended development database.
