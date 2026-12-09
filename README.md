<p align="center"><img src="brand/qiris-wordmark-dark-792.png" alt="QIRIS" width="396"></p>

# Q-Studio by QIRIS

An integrated quantum software studio: write quantum programs in Qiskit, Cirq, PennyLane or OpenQASM, see them as circuits, edit circuits visually and get code back, simulate with or without noise, inspect states (Bloch spheres, Q-sphere, statevector, density matrix, entanglement), track experiments, and share projects inside an organisation. Hardware providers plug in through adapters.

Q-Studio is a product of the **QIRIS Quantum Sensing and Communication Division** of **Aion-IA Quantum Research Company** · [www.aion-ia.in](https://www.aion-ia.in).

> **Status:** release 1.0.0 (initial delivery). [`BUILD_STATUS.md`](BUILD_STATUS.md) separates what was verified from what was written but not executed. It also lists what still needs external accounts. Read it before deploying.

## Contents of this repository

| Path | What it is |
|---|---|
| `apps/web` | React 19 + TypeScript single-page app (esbuild). Public site, auth screens, IDE, designer, labs, admin |
| `apps/api` | HTTP API (Starlette + Pydantic), sessions/API keys, RBAC, tenancy, billing, exports |
| `apps/worker` | Job worker: claims jobs from PostgreSQL, runs them in a resource-limited sandbox, stores results |
| `packages/quantum-core` | `qstudio_quantum`: QSIR, gate library, simulator, parsers, code generators, algorithms, provider adapters |
| `packages/design-system` | Design tokens (`tokens.json`), the single source for UI and chart colours |
| `database` | Versioned SQL migrations (schema, row-level security, reference data), role bootstrap, demo seed |
| `infrastructure` | Dockerfiles, nginx config, Terraform (network + platform modules, dev/staging/prod) |
| `tests` | Quantum-core, API integration, sandbox, and browser acceptance tests |
| `brand` | Official QIRIS logo files (originals plus exact resized copies; never redrawn) |

## Capabilities

**Accounts and organisations.** The product covers the following:
- Registration with email verification, login with lockout, password reset and TOTP multi-factor authentication.
- Session management and revocation, scoped API keys, and Google sign-in (needs credentials).
- Data export and consent records.
- Organisations, workspaces, roles (owner, administrator, billing admin, researcher, developer, viewer) and invitations.
- Per-project sharing. Tenant isolation is enforced by PostgreSQL row-level security as well as application checks.

**Projects.** Projects hold files (Python, OpenQASM, Markdown, data), with the following:
- Autosave and optimistic concurrency.
- Named versions with restore, duplicate, archive, search, comments and an activity feed.
- Templates for Qiskit, Cirq, PennyLane, OpenQASM and plain Python.
- ZIP export/import with path and size safety checks.

**Circuits.** QSIR is a framework-neutral circuit representation, validated and content-hashed. Conversion works in both directions:
- *Code → circuit* by static analysis of Qiskit, Cirq and PennyLane source, plus OpenQASM 2/3 parsing.
- *Circuit → code* for Qiskit, Cirq, PennyLane, OpenQASM 2, OpenQASM 3 and QSIR JSON.
- Every conversion carries a fidelity label: `exact`, `equivalent`, `approximate`, `partial` or `unsupported`. It also carries line-level diagnostics.

The visual designer supports drag-and-drop gates, parameters and symbols, conditions and undo/redo, and stays in sync with the code.

**Simulation.** The native simulator offers:
- Statevector up to 24 qubits and density matrix up to 12.
- Noise channels: depolarising, bit/phase flip, amplitude/phase damping and readout error.
- Mid-circuit measurement, reset, and classically conditioned gates.
- Seeded reproducibility.

"Run natively" executes your Python in the sandbox with the framework SDK when it is installed in the worker image.

**Visualisation.** Available views:
- Histograms with Wilson confidence intervals, probability tables, statevector tables and density-matrix heatmaps.
- Per-qubit Bloch spheres from reduced density matrices, and the Q-sphere.
- Entanglement entropy, concurrence, negativity and mutual information.
- Parameter sweeps, ideal-vs-noisy comparison, run comparison (TVD/Hellinger) and a plot studio.

Every chart uses the design-system palette and can be exported to SVG or PNG and viewed as a table. Measured hardware counts are never turned into a "state": state views appear only for simulator runs.

**Hardware (v1.1).** IBM Quantum and Amazon Braket run through your own provider accounts:
- Backend discovery, configuration/queue and calibration snapshots with retrieval timestamps.
- Exactly-once submission, provider status with raw status and queue position, cancellation.
- Result retrieval normalised to `qstudio.result/1`; a job succeeds only after results are stored. If retrieval fails, the job shows `unknown` with a **Retry result retrieval** action that never resubmits.
- Cost estimates only from admin-entered rate cards (with source and date) or provider-reported figures, and workspace/project budgets enforced before submission. Your provider bills you directly.
- Comparison reports across local ideal, noisy and hardware runs, with distances only for comparable pairs.
- Adapters are verified with contract fixtures, not yet against live accounts (see docs/HARDWARE_PROVIDERS.md).

**Knowledge Copilot (v1.1).** A structured, fully local assistant: explains circuits (QSIR metrics, gate-by-gate roles, structural patterns), static-analysis diagnostics, failed runs (timeline evidence, retry and charge guidance), results and comparisons, checks backend compatibility, lists algorithm templates and searches 100 version-controlled articles with PostgreSQL full-text search. Every answer cites its evidence; it never executes code, submits jobs or uses an external model (docs/KNOWLEDGE_COPILOT.md).

**Algorithm library.** The library has 14 documented, parameterised entries, each with explanation, maths, scope and limitations:
- Bell, GHZ, teleportation, superdense coding.
- Deutsch–Jozsa, Bernstein–Vazirani, Simon, Grover.
- QFT, QPE, Shor for N = 15.
- VQE (H₂), QAOA (Max-Cut), a variational classifier.

**Platform.** Further capabilities:
- Experiment registry.
- Provider registry with encrypted credentials, plus IBM Quantum and Amazon Braket adapters (unverified, see status).
- Plans, quotas and usage, with a Stripe/Razorpay abstraction and verified webhooks. Billing is server-authoritative.
- Knowledge Copilot: fully local (no external AI, embeddings or search services); answers only from verified Q-Studio knowledge and your authorised data.
- Notifications, audit log, and PDF/CSV/JSON exports.

## Quick start (local)

Prerequisites:
- Python 3.13
- Node 22
- PostgreSQL 16 running locally, with a superuser you can use once

```bash
cp .env.example .env                       # then set passwords and QSTUDIO_SECRET_KEY (see DEVELOPMENT.md)
pip install -r apps/api/requirements.txt -r requirements-dev.txt
(cd apps/web && npm install && npm run build)
source scripts/dev-env.sh                  # loads .env, sets PYTHONPATH

# one-time database setup (DATABASE_SETUP.md explains each step)
OWNER_PW=... APP_PW=... WORKER_PW=... make bootstrap-db ADMIN_DATABASE_URL=postgresql://postgres:<pw>@127.0.0.1:5432/postgres
make migrate && make migrate-verify

make api       # terminal 1 → http://127.0.0.1:8000
make worker    # terminal 2
```

Open http://127.0.0.1:8000 and register an account. In development, verification emails are written to `var/outbox/` instead of being sent; open the newest file there and follow its link. To get a few ready-made projects whose results come from real simulator runs:

```bash
QSTUDIO_DEMO_PASSWORD='<choose one>' make seed
```

With Docker (not executed in the build sandbox; see BUILD_STATUS):

```bash
cp .env.example .env    # set the three DB passwords + QSTUDIO_SECRET_KEY
docker compose up --build    # → http://localhost:8080
```

## Tests

```bash
make test             # quantum core + sandbox unit tests (no database)
make test-all         # everything, incl. API integration and browser acceptance (needs TEST_ADMIN_DATABASE_URL)
```

The integration fixture creates a throw-away database `qstudio_test_<random>`, migrates it, and starts the API and a worker on free ports.

## Documentation

| Document | Covers |
|---|---|
| [DEVELOPMENT.md](DEVELOPMENT.md) | Local setup, layout, conventions, how to add gates/parsers/providers/routes |
| [docs/HARDWARE_PROVIDERS.md](docs/HARDWARE_PROVIDERS.md) | IBM Quantum and Amazon Braket setup, hardware job lifecycle, estimates and budgets |
| [docs/KNOWLEDGE_COPILOT.md](docs/KNOWLEDGE_COPILOT.md) | Knowledge Copilot user guide (local, verified, sourced answers) |
| [docs/KNOWLEDGE_AUTHORING.md](docs/KNOWLEDGE_AUTHORING.md) | Authoring, validating and indexing knowledge articles and mappings |
| [docs/RELEASE_NOTES_v1.1.md](docs/RELEASE_NOTES_v1.1.md) | v1.1 changes, API changes, migration 0008 upgrade notes |
| [DATABASE_SETUP.md](DATABASE_SETUP.md) | Roles, migrations, row-level security, backups, RDS |
| [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md) | Step-by-step AWS deployment with Terraform + ECS Fargate |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Components, data flow, tenancy model, job lifecycle (Mermaid diagrams) |
| [SECURITY.md](SECURITY.md) | Threat model, controls, sandbox limitations, reporting |
| [API_REFERENCE.md](API_REFERENCE.md) | Every endpoint (generated from the code) |
| [QUANTUM_ENGINE.md](QUANTUM_ENGINE.md) | QSIR, simulator maths, noise, conversion fidelity, state views |
| [BUILD_STATUS.md](BUILD_STATUS.md) | Verified vs unverified, external dependencies, gaps |

## Brand

The QIRIS mark and wordmark in `brand/` are the official artwork. Derived sizes are produced only by `scripts/brand_assets.py` (Lanczos resampling, no recolouring or redrawing). Do not alter them.

## Licence

Proprietary. © 2026 Aion-IA Quantum Research Company. See [LICENSE](LICENSE).
