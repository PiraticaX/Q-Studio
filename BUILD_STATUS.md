# BUILD_STATUS — Q-Studio by QIRIS

Last updated: 2026-11-11 · Release: 1.0.0 (initial delivery)

This file records what is implemented, what was verified, and what still depends on external
accounts, network access or further engineering. It is kept current at every milestone.

## Build environment constraints (this release)

The development sandbox had **no network access for package installation**. Consequences:

| Planned component | Status in this build | Reason / substitute |
|---|---|---|
| Next.js | Not used | Not installable. React 19 + TypeScript SPA bundled with esbuild (installed). |
| FastAPI | Not used | Not installable. Starlette 1.7 (FastAPI's foundation) + Pydantic 2 with an equivalent request/validation layer (`apps/api/qstudio_api/http.py`). |
| SQLAlchemy / Alembic | Not used | Not installable. Versioned SQL migrations + runner with checksum protection (`qstudio_api/db/migrate.py`). |
| psycopg | Not used | Not installable. Pure-Python PostgreSQL v3 protocol driver (`qstudio_api/db/pgwire.py`) supporting TLS and SCRAM-SHA-256; verified against PostgreSQL 16. |
| Monaco Editor | Not used | Not installable. `CodeEditor` component (highlight.js) with diagnostics, find/replace (regex), completion, comment toggling, auto-indent, undo/redo. Props are shaped for a Monaco adapter. |
| Three.js / Plotly | Not used | Not installable. D3 (installed) for 2-D charts; custom SVG 3-D projection for Bloch sphere, Q-sphere and 3-D plots. |
| Qiskit / PennyLane / Cirq SDKs | Not installed | Native Q-Studio simulator executes QSIR. Framework code is converted by **static AST parsing** (no SDK needed). "Run natively" executes user Python in the sandbox and reports `sdk_not_installed` when the SDK is absent. |
| Terraform CLI | Not installed | Terraform code written (modules `network`, `platform`; envs `dev`/`staging`/`prod`; `bootstrap-state`). Only a static cross-reference check was run (every `var.`, `local.`, resource and data reference resolves; braces balance). **`terraform fmt`, `validate`, `plan` and `apply` were not run.** CI runs `fmt -check` + `validate`. |
| Docker daemon | Not running | Dockerfiles and docker-compose written but **images were not built and compose was not started here**. The compose bootstrap SQL was executed directly against PostgreSQL. |
| boto3 | Not installed | S3 store and Braket adapter written against the boto3 API; **unexecuted**. |

## Verified in this build

* PostgreSQL 16: migrations 0001–0007 applied with the custom driver; `migrate verify` passes (RLS on all tenant tables, no role bypasses RLS).
* Database bootstrap verified on scratch databases both ways: `database/bootstrap/create_roles_and_database.sql` via `psql` (including a password containing a quote), and the RDS-style `python -m qstudio_api.db.bootstrap` followed by `migrate up` + `verify`.
* Demo seeder (`database/seeds/seed_demo.py`) run twice against the live API + worker: four projects created through the public API, every job `succeeded`, second run idempotent.
* API (uvicorn) + worker running against PostgreSQL; full journey exercised over HTTP and in Chromium.
* Automated tests: **111 passing, 0 failing** (`pytest tests`, 32 s, final run 2026-11-08): 70 quantum-core (scientific reference vectors, conversions, algorithms), 32 API (28 integration against live API + PostgreSQL — auth, CSRF, MFA, API keys, tenant isolation at API and database level, RBAC, projects, files, versions, jobs, sandbox, exports/imports, billing, provider secrets — plus 4 configuration-hardening tests), 8 sandbox unit tests, 1 browser acceptance journey in Chromium (spec §18 steps 1–21, screenshots in `test-results/e2e`).
* Mermaid diagrams in ARCHITECTURE.md rendered successfully with `mmdc` (syntax verified).
* API_REFERENCE.md generated from the live route registry (130 endpoints).
* Web bundle builds with esbuild; UI checked visually in dark and light themes.
* TypeScript typecheck: **not clean in this environment** because `@types/react` is not installed (all remaining errors are missing JSX/React typings). Genuine inference errors found by `tsc` were fixed. Run `npm install && npm run typecheck` once network installs are available.

## Implemented features (summary)

See README.md → "Capabilities" for the full list. Highlights: registration with email verification, login with lockout, password reset, TOTP MFA, sessions, API keys, Google OIDC (needs credentials); organisations, workspaces, roles, invitations, project sharing; projects with files, autosave, optimistic concurrency, versions/restore, comments, activity; QSIR with validation and hashing; code→circuit for Qiskit/Cirq/PennyLane/OpenQASM 2/3 and circuit→code for all five targets with fidelity labels; statevector and density-matrix simulation with noise, mid-circuit measurement and feed-forward; visual circuit designer; Bloch sphere, Q-sphere, statevector, density matrix, entanglement metrics, histograms with confidence intervals; plot studio; datasets; algorithm library (14 entries incl. Shor N=15, VQE, QAOA, QML); experiment registry and run comparison; simulation lab (noise, ideal vs noisy, parameter sweeps); provider registry with IBM Quantum and Amazon Braket adapters; plans, quotas, Stripe/Razorpay abstraction; AI Copilot abstraction; audit log; notifications; exports (code, QASM, QSIR, SVG/PNG/PDF diagrams, CSV/JSON results, PDF reports, project ZIP) and safe import.

## Outstanding — external dependencies (cannot be completed without accounts/credentials)

| Item | What is needed |
|---|---|
| Email delivery | SMTP / Amazon SES credentials (`QSTUDIO_EMAIL_BACKEND=smtp`). Development uses the local outbox. |
| Google sign-in | `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` and an OAuth consent screen. Code path untested against Google. |
| IBM Quantum hardware | IBM Cloud API key + service CRN, and the SDK image (`WITH_FRAMEWORKS=1`). Adapter unverified against a live account; **result retrieval for hardware jobs is not implemented** (jobs end with `results_not_implemented` after the provider reports completion). |
| Amazon Braket | AWS account with Braket enabled, results bucket, boto3 in the worker image. Unverified. |
| Payments | Stripe or Razorpay merchant account and price/plan IDs. Webhook signature verification implemented; end-to-end payment flow untested. |
| AI Copilot | `ANTHROPIC_API_KEY` + `QSTUDIO_COPILOT_MODEL`. Untested against the live API. |
| AWS deployment | AWS account, domain, Route 53 hosted zone. Terraform/Docker not executed in this sandbox. |

## Outstanding — engineering work (not yet implemented)

* Azure Quantum, Quantinuum, Rigetti, IonQ, D-Wave, Pasqal, CUDA-Q adapters (listed as `unsupported`).
* Real-time collaborative editing (the data model uses per-file revisions; a CRDT/OT channel can be added on top).
* Python debugger (breakpoints), Jupyter notebooks, integrated terminal, Git integration, educator/classroom features, SSO (SAML/OIDC enterprise), SCIM, recovery codes, passkeys.
* Stabilizer / tensor-network / MPS simulators; transpiler/compilation passes and resource estimation beyond depth/gate counts.
* Parquet/NPZ exports; Monaco/Three.js/Plotly adoption once installable.
* Redis-backed distributed rate limiting (current limiter is per process; AWS WAF provides the global rate rule).

## Changes in the final hardening pass

* Development-only conveniences (e-mail outbox endpoint, insecure default secret key) now require `QSTUDIO_ENV=development|test` **and** a loopback `QSTUDIO_PUBLIC_URL`; `staging` is hardened like `production`. All AWS environments run hardened, so SMTP must be configured before the API starts there (AWS_DEPLOYMENT.md §27).
* Bootstrap SQL quotes passwords with `:'var'`; docker-compose publishes PostgreSQL on loopback only.
* WAF gains the AWS IP-reputation rule group; staging enables VPC flow logs; optional `provider_assume_role_arns` for Amazon Braket roles.

## Execution lifecycle hardening (2026-11-11)

* Local worker failures during sandbox startup now transition the affected run directly to `failed` with the stable `worker_internal_error` code and a lifecycle event/log. They no longer wait for stale-heartbeat recovery to make the failure visible.
* Stale local jobs retain the explicit `worker_lost` result; they are never retried or reported as successful automatically.
* Experiment Registry status is calculated across all runs: an active run is shown while one exists; otherwise recorded failures, timeouts and unknown outcomes take precedence over successes. Counts and ordering use the immutable job records.
* Runs and Experiment Registry views poll while active jobs exist, complementing the job-detail SSE stream.
* Linux workers enforce the configured address-space resource limit. On macOS, Python can expose but reject `RLIMIT_AS` changes; sandbox startup continues with `memory_limit: best_effort_macos` in the execution manifest. Production Linux containers retain the enforced limit.

## Verification blocker (local environment, 2026-11-11)

* The API integration suite requires a disposable PostgreSQL database and a role with `CREATEDB`/`CREATEROLE`. The configured local roles do not have those privileges (and no privileges were changed), so the lifecycle integration tests cannot be run here until a dedicated test-admin DSN is supplied. Unit and worker/quantum suites remain runnable.

## Known risks to review before production

* **Sandbox strength.** The native-code sandbox (rlimits, uid drop, scrubbed env, audit hook) is defence-in-depth, not a hard isolation boundary; Fargate allows no seccomp/namespaces. Before opening "Run natively" to untrusted public users, move native execution to a micro-VM/gVisor tier (SECURITY.md §6). QSIR simulation does not execute user code.
* **Secret-key rotation** has no tooling yet; losing `QSTUDIO_SECRET_KEY` makes stored provider credentials and MFA secrets unreadable.
* **Generated framework code** has been round-tripped through Q-Studio's own parsers only, never executed with the real SDKs.

## How to resume

1. `source scripts/dev-env.sh` (loads `.env`, sets `PYTHONPATH`).
2. `make test` (unit) / `make test-all` (needs `TEST_ADMIN_DATABASE_URL`).
3. Pick an item from the lists above; keep `BUILD_STATUS.md` and the docs in sync.
