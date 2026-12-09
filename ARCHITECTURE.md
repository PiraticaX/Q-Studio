# Architecture

## 1. System context

```mermaid
flowchart LR
  user([Researcher / developer / student])
  admin([Organisation admin])
  subgraph QS[Q-Studio]
    web[Web app<br/>React SPA]
    api[API<br/>Starlette + Pydantic]
    worker[Execution worker<br/>sandboxed]
    db[(PostgreSQL 16<br/>data + job queue)]
    obj[(Object storage<br/>S3 / local)]
  end
  smtp[[Email: SMTP / SES]]
  google[[Google OIDC]]
  pay[[Stripe / Razorpay]]
  ai[[Anthropic API]]
  qpu[[IBM Quantum / Amazon Braket]]

  user --> web
  admin --> web
  web -- HTTPS JSON + SSE --> api
  api --> db
  api --> obj
  worker --> db
  worker --> obj
  api --> smtp
  api --> google
  pay -- signed webhooks --> api
  api --> ai
  worker --> qpu
```

Every arrow from Q-Studio to an external service is optional. Without credentials, the feature is shown as not configured; it is not simulated.

## 2. Components

| Component | Responsibility | Key modules |
|---|---|---|
| **Web** | Public site, auth flows, IDE, circuit designer, visualisation, labs, settings, admin. No secrets, no build-time env | `apps/web/src/pages`, `viz/`, `circuit/` |
| **API** | Authentication, sessions/API keys, RBAC, tenancy, projects/files/versions, conversion (static), job submission, results, billing, exports, Knowledge Copilot (local) | `apps/api/qstudio_api/routes/*`, `http.py`, `services/*` |
| **Worker** | Claims jobs, runs them in a sandbox (local engine or user code), talks to providers, stores logs/results, accounts usage | `apps/worker/qstudio_worker/*` |
| **Quantum core** | QSIR, simulator, parsers, generators, algorithms, provider adapters. Pure library shared by API and worker | `packages/quantum-core/qstudio_quantum` |
| **PostgreSQL** | System of record, RLS tenant isolation, job queue (`SKIP LOCKED`), notifications | `database/migrations` |
| **Object storage** | File blobs, large results, exports | `services/storage.py` |

The API **never executes user code**; it only parses source with `ast`. Execution happens in the worker's sandbox ([SECURITY.md §6](SECURITY.md)).

## 3. Request path and tenancy

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser
  participant A as API (@api decorator)
  participant P as PostgreSQL (qstudio_app)
  B->>A: PATCH /api/v1/projects/{id}<br/>Cookie qs_session, X-CSRF-Token
  A->>A: rate limit · size limit · validate body (Pydantic)
  A->>P: session lookup by SHA-256(token)
  A->>A: check status, verification, CSRF, API-key scope
  A->>P: BEGIN then set_config('app.user_id', uid, true)
  A->>P: require_project(..., "project.edit") — RBAC
  A->>P: UPDATE projects ... (RLS policy re-checks membership)
  A->>P: INSERT audit_logs / project_activity
  A->>P: COMMIT
  A-->>B: 200 JSON + X-Request-Id
```

Tenant isolation is enforced twice:
1. Explicitly in application code, through `services/access.py`.
2. Implicitly by PostgreSQL RLS for the `app.user_id` set at the start of every transaction.

The organisation → workspace → project hierarchy:

```mermaid
erDiagram
  ORGANISATION ||--o{ ORGANISATION_MEMBER : has
  ORGANISATION ||--o{ WORKSPACE : contains
  ORGANISATION ||--o{ SUBSCRIPTION : billed_by
  WORKSPACE ||--o{ WORKSPACE_MEMBER : has
  WORKSPACE ||--o{ PROJECT : contains
  WORKSPACE ||--o{ PROVIDER_CREDENTIAL : owns
  PROJECT ||--o{ PROJECT_MEMBER : shared_with
  PROJECT ||--o{ PROJECT_FILE : has
  PROJECT ||--o{ PROJECT_VERSION : snapshots
  PROJECT ||--o{ CIRCUIT : has
  CIRCUIT ||--o{ CIRCUIT_VERSION : versions
  PROJECT ||--o{ EXPERIMENT : groups
  EXPERIMENT ||--o{ EXECUTION_JOB : runs
  EXECUTION_JOB ||--o{ JOB_EVENT : emits
  EXECUTION_JOB ||--o| EXECUTION_RESULT : produces
  EXECUTION_JOB ||--o{ EXECUTION_LOG : writes
  USER ||--o{ ORGANISATION_MEMBER : is
  USER ||--o{ WORKSPACE_MEMBER : is
  USER ||--o{ SESSION : holds
  USER ||--o{ API_KEY : holds
```

## 4. Code ⇄ circuit

```mermaid
flowchart LR
  subgraph src[Source]
    qk[Qiskit .py]; cq[Cirq .py]; pl[PennyLane .py]; q2[OpenQASM 2]; q3[OpenQASM 3]
  end
  subgraph parse[Static front-ends — no execution]
    ast[Python AST +<br/>abstract interpreter]; qasm[QASM parser]
  end
  qsir{{QSIR v1<br/>validated · hashed}}
  subgraph gen[Generators]
    gq[Qiskit]; gc[Cirq]; gp[PennyLane]; g2[QASM 2]; g3[QASM 3]; gj[QSIR JSON]
  end
  designer[[Visual designer]]
  sim[[Simulator]]
  qk & cq & pl --> ast --> qsir
  q2 & q3 --> qasm --> qsir
  designer <--> qsir
  qsir --> gq & gc & gp & g2 & g3 & gj
  qsir --> sim
```

Every arrow into or out of QSIR produces a **fidelity label** (`exact` · `equivalent` · `approximate` · `partial` · `unsupported`) with line-level diagnostics. The IDE shows code and circuit side by side and synchronises them through this path.

## 5. Job lifecycle

```mermaid
stateDiagram-v2
  [*] --> queued: POST /projects/{id}/jobs<br/>(quota, idempotency key, validation)
  queued --> running: worker claims<br/>FOR UPDATE SKIP LOCKED
  queued --> cancelled: user cancels
  running --> succeeded: result stored
  running --> failed: error / sdk_not_installed / worker_lost
  running --> timed_out: CPU or wall limit
  running --> cancelled: cancel observed (process group killed)
  queued --> submitted: provider job (hardware)
  submitted --> running: provider reports running
  running --> unknown: provider status unavailable
  succeeded --> [*]
  failed --> [*]
  timed_out --> [*]
  cancelled --> [*]
  unknown --> [*]
```

The worker loop:

```mermaid
sequenceDiagram
  participant W as Worker (qstudio_worker)
  participant D as PostgreSQL
  participant S as Sandbox child (uid 65534)
  participant O as Object store
  loop poll
    W->>D: claim next queued job (SKIP LOCKED), status=running
    W->>S: spawn python -I, rlimits, scrubbed env, stdin = job spec
    S-->>W: stdout/stderr lines (capped) → execution_logs, job_events
    W->>D: heartbeat_at = now() (periodic), check cancel flag
    S-->>W: result.json (counts, probabilities, state views, manifest)
    W->>O: large payloads
    W->>D: execution_results, status=succeeded, usage_records, notification
  end
```

Clients follow progress through `GET /api/v1/jobs/{id}/events` (Server-Sent Events) or by polling.

### 5.1 Provider (hardware) jobs — v1.1

Provider jobs are a database-driven state machine; no worker blocks for the life of a hardware job.

```mermaid
stateDiagram-v2
  [*] --> queued: preflight, estimate, budget (rows locked)
  queued --> failed: budget_rejected
  queued --> provisioning: worker with role "provider" claims
  provisioning --> compiling: submission_started_at written (write-once)
  compiling --> submitted: provider accepted (provider_job_id stored)
  compiling --> failed: provider rejected (never retried)
  compiling --> unknown: outcome unknown (network / worker loss)
  submitted --> running: poll (next_poll_at lease)
  running --> collecting: provider completed
  collecting --> succeeded: results retrieved + validated (qstudio.result/1)
  collecting --> unknown: retrieval failed (result_state = retrieval_failed)
  unknown --> collecting: user "Retry result retrieval" (no resubmission)
  submitted --> cancelled: cancel accepted by provider
  running --> failed: provider failure
```

* `claim()` never picks a job that has a provider job id or a submission marker.
* `claim_provider_poll()` leases due jobs with `FOR UPDATE SKIP LOCKED` and `next_poll_at = now() + lease`; a crashed worker's job is picked up after the lease.
* `result_collection_attempts` has a unique partial index on in-progress attempts per job, so duplicate collection is impossible even across workers.
* A trigger makes run provenance immutable after submission (spec, hashes, shots, seed, provider, backend, owner) and the provider job id, environment and submission marker write-once; stored results cannot be updated.
* Workers run `simulation`, `provider` or both (`QSTUDIO_WORKER_ROLES`).

## 5.2 Knowledge Copilot (v1.1)

```mermaid
flowchart LR
  K[knowledge/*.md + mappings/*.json] -->|validate, hash, upsert| I[(knowledge_documents\ntsvector + GIN)]
  U[UI chips / question] -->|ids + query| R[POST /knowledge-copilot/resolve]
  R --> N[intent detection\nfixed vocabulary]
  N --> C[composer: templates]
  C -->|RLS + require_project| D[(circuits, jobs, events,\nresults, snapshots)]
  C -->|full-text search| I
  C --> A[answer: facts, sections,\nevidence, limitations]
```

No network clients, model calls or embeddings exist on this path. Private project data is resolved per request after permission checks and never enters the global index.

## 6. Results, visualisation and theming

* Results store counts, exact probabilities (simulator), state views (simulator only), metrics, warnings, the seed and an environment manifest.
* The web app renders charts with D3, and Bloch spheres, the Q-sphere and 3-D plots with a small SVG projection engine. All colours come from `packages/design-system/tokens.json`, through generated CSS variables (`tokens.css`) and `viz/theme.ts`.
* Server-side images (PNG/SVG/PDF exports, reports) use matplotlib configured from the same tokens.
* No component uses a library default palette or a rainbow colour map.

## 7. Deployment (AWS)

```mermaid
flowchart TB
  inet((Internet)) --> waf[AWS WAF] --> alb[ALB · ACM TLS]
  subgraph vpc[VPC]
    subgraph pub[Public subnets]
      alb; nat[NAT gateway]
    end
    subgraph priv[Private subnets]
      apiS[ECS Fargate: api]
      webS[ECS Fargate: web · nginx]
      wrk[ECS Fargate: worker<br/>no inbound]
      rds[(RDS PostgreSQL 16<br/>Multi-AZ in prod)]
      task1[[one-off: db-bootstrap]]
      task2[[one-off: migrate]]
    end
  end
  alb -- /api/* --> apiS
  alb -- / --> webS
  apiS --> rds
  wrk --> rds
  task1 --> rds
  task2 --> rds
  apiS --> s3[(S3 objects)]
  wrk --> s3
  wrk --> nat --> prov[[Quantum provider APIs]]
  apiS --> sm[[Secrets Manager · KMS]]
  wrk --> sm
  apiS & wrk & webS --> cw[[CloudWatch logs / alarms]]
```

See [AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md) for the procedure, and `infrastructure/terraform` for the code (modules `network` and `platform`; environments `dev`, `staging` and `prod`).

## 8. Key design decisions

| Decision | Rationale |
|---|---|
| PostgreSQL as job queue | One stateful dependency. `SKIP LOCKED` gives safe concurrent claiming, and jobs, events and results commit transactionally. Redis/SQS can replace it behind the same claim interface if throughput requires |
| RLS in addition to application checks | A missed check fails closed. Also verified by tests that query the database directly as the app role |
| QSIR as the single interchange | Designer, parsers, generators, simulator and providers agree on one validated model. Provenance via content hash |
| Static parsing for code → circuit | Never executes untrusted code in the API, and gives line-precise diagnostics. Programs that need runtime evaluation run natively in the sandbox instead |
| Simulator-only state views | Hardware returns samples. Presenting a "state" from counts would be fabricated |
| Server-authoritative billing | Plans change only on verified provider webhooks. Quotas are enforced in the API |
| Starlette + Pydantic, esbuild SPA | The intended FastAPI / Next.js stack could not be installed in the build environment. Starlette is FastAPI's foundation, and the `@api` decorator provides the same validation contract. See BUILD_STATUS |
