# Q-Studio v1.1 — release notes and upgrade guide (in progress)

Scope delivered in this increment: **Milestone 0** (capability model and result contract) and
**Milestone 1** (IBM Quantum and Amazon Braket production adapters, estimates, budgets, comparison
report). Milestones 2–10 are **not started**; see "Not in this increment".

## Highlights

* Hardware jobs now complete end to end: submission → provider status/queue → result retrieval →
  normalised `qstudio.result/1` → `succeeded`. Previously they ended as `results_not_implemented`.
* Explicit result-retrieval state (`result_state`: `none`, `pending`, `collected`,
  `retrieval_failed`) with a user-initiated, duplicate-safe **Retry result retrieval** that never
  resubmits the circuit.
* Exactly-once submission: write-once submission marker in the database plus Braket `clientToken`.
* Provider polling is database-driven (`next_poll_at` lease), so no worker blocks for the lifetime
  of a hardware job, and a restarted worker resumes monitoring.
* Backend discovery and calibration snapshots (timestamped, raw payload kept with secrets removed).
* Rate cards, cost estimates and budgets with server-side hard blocks, recorded in the audit log
  and job timeline.
* Comparison report with run classes and validity rules for TVD/Hellinger.
* Immutable run provenance enforced by a database trigger; immutable stored results.
* Worker pools: `QSTUDIO_WORKER_ROLES=simulation,provider` (default both).

## Statuses

No new lifecycle status was added. The existing set (`queued`, `provisioning`, `compiling`,
`submitted`, `running`, `collecting`, `succeeded`, `failed`, `cancelled`, `timed_out`, `unknown`)
keeps its meaning. New states are expressed with `result_state` and stable error codes:

| Situation | status | error_code | result_state |
|---|---|---|---|
| Provider completed, results retrieved | `succeeded` | — | `collected` |
| Provider completed, retrieval failed | `unknown` | `result_retrieval_failed` | `retrieval_failed` |
| Submission outcome unknown (network/worker failure mid-submit) | `unknown` | `submission_state_unknown` | `none` |
| Provider rejected the submission | `failed` | provider code (e.g. `provider_rejected`, `sdk_missing`) | `none` |
| Provider reported failure | `failed` | `provider_failed` | `none` |
| Budget blocked the submission | `failed` | `budget_exceeded` / `budget_estimate_unavailable` / `budget_currency_mismatch` | `none` |
| Status unreadable (non-retryable) | `unknown` | e.g. `credentials_invalid`, `provider_not_found` | `pending` |
| Connection revoked while active | `unknown` | `credential_revoked` | `pending` |
| No final provider state within `QSTUDIO_PROVIDER_MONITOR_HOURS` | `unknown` | `monitoring_window_expired` | `pending` |
| Worker died before submission started | `failed` | `worker_lost` | `none` |

Provider "queued" is shown as Q-Studio `submitted` with the raw provider status, because Q-Studio
`queued` means "waiting for a Q-Studio worker".

New job event types: `backend_selected`, `estimate_created`, `budget_checked`, `budget_rejected`,
`provider_submitted`, `submission_rejected`, `submission_unknown`, `provider_progress`,
`result_collection_started`, `result_collected`, `result_retrieval_failed`,
`collection_retry_requested`, `cancel_failed`.

## API changes

New:
* `POST /api/v1/jobs/{job_id}/collect` — retry result retrieval (permission `job.hardware`).
* `POST /api/v1/provider-connections/{cred_id}/backends/refresh` — live discovery, stored.
* `GET  /api/v1/provider-connections/{cred_id}/backend?backend=` — latest details/calibration snapshots.
* `POST /api/v1/provider-connections/{cred_id}/backend/refresh` — `{"backend", "kind": "details"|"calibration"}`.
* `GET/POST /api/v1/workspaces/{ws_id}/rate-cards`, `DELETE /api/v1/rate-cards/{id}` (writes: `budget.manage`).
* `GET/POST /api/v1/workspaces/{ws_id}/budgets`, `PATCH/DELETE /api/v1/budgets/{id}` (writes: `budget.manage`).
* `POST /api/v1/projects/{project_id}/hardware/estimate` — preflight (estimate, budgets, snapshot freshness).

Changed:
* `GET /api/v1/provider-connections/{cred_id}/backends` now returns the **stored** snapshot (no
  provider call); use `…/backends/refresh` for a live read.
* `POST /api/v1/projects/{project_id}/jobs` (hardware): validates measurements, shots, noise and
  program kind; returns `estimate` and `budget`; 402 on budget rejection with `details.job_id`.
  New optional field `estimated_seconds` for time-priced rate cards.
* `POST /api/v1/jobs/{job_id}/rerun` accepts `{"confirm_hardware": true}`; hardware re-runs without
  it return 409 `confirmation_required`.
* `GET /api/v1/jobs/{job_id}` adds `hardware`, `result_state`, `provider_metadata`,
  `submitted_at`, `collection_attempts`, `estimate`, `can_retry_collection`.
* `GET /api/v1/compare` adds `run_class`, `valid`, `reason`, `hellinger_distance`, `classes`,
  `not_included`; invalid pairs have `null` distances.
* Provider catalogue capabilities gain `result_retrieval`, `calibration_data`, `backend_discovery`,
  `cost_estimate_source`, `submission_idempotency`, `hybrid_jobs`, `gpu`; providers gain
  `feature_flag` and `verified_live`.
* Provider connections: required credential fields are enforced; Braket connections expose
  `external_id`; IBM gains an optional `region`; Braket gains optional encrypted access keys.

## Database migration 0008

`database/migrations/0008_hardware_execution.sql` (new; earlier migrations are unchanged):

* `execution_jobs`: `result_state`, `provider_metadata`, `submission_started_at`, `submitted_at`,
  `next_poll_at`, `poll_count`, `collection_attempts`; poll index; provenance trigger.
* `execution_results`: immutability trigger.
* New tables with RLS: `result_collection_attempts` (unique in-progress attempt per job),
  `provider_backend_snapshots`, `provider_rate_cards`, `cost_estimates`, `budgets`.
* Permission `budget.manage` (owner, admin, billing_admin); grants and worker policies.
* Backfill: existing succeeded jobs with stored results get `result_state = 'collected'`.

Upgrade:

```bash
python -m qstudio_api.db.migrate status
python -m qstudio_api.db.migrate up
python -m qstudio_api.db.migrate verify
```

Run the migration with the schema-owner role while the worker is stopped (it adds a trigger and
columns to `execution_jobs`). Hardware jobs that ended as `results_not_implemented` before the
upgrade keep that outcome; check their results in the provider console.

## Operations

| Variable | Default | Meaning |
|---|---|---|
| `QSTUDIO_WORKER_ROLES` | `simulation,provider` | Which job types a worker claims |
| `QSTUDIO_PROVIDER_POLL_SECONDS` | `15` | Interval between provider status checks |
| `QSTUDIO_PROVIDER_LEASE_SECONDS` | `120` | Poll lease; a crashed worker's job is picked up after this |
| `QSTUDIO_PROVIDER_MONITOR_HOURS` | `72` | After this a job with no final provider state becomes `unknown` |
| `QSTUDIO_COLLECTION_ATTEMPTS` | `3` | Automatic retrieval attempts for transient errors |
| `QSTUDIO_IBM_API_VERSION` | `2025-05-01` | IBM `IBM-API-Version` header |
| `QSTUDIO_BRAKET_ALLOW_AMBIENT_CREDENTIALS` | unset | `1` lets single-tenant installs use the worker's own AWS credentials |

Provider workers need `apps/worker/requirements-providers.txt` installed in their image.

## Knowledge Copilot (fully local)

* Replaces the external-model Copilot. No external AI, embeddings, vector database or external search; works offline.
* Migration `0009_knowledge_copilot.sql`: `knowledge_documents` (weighted tsvector, GIN), `knowledge_document_links`, `knowledge_diagnostic_mappings`, `knowledge_job_error_mappings`, `knowledge_index_runs`, `knowledge_copilot_feedback` (RLS), `knowledge_usage_daily` (aggregate, no identifiers), `app_knowledge_feedback_summary()`, `copilot_messages.legacy` (existing rows → legacy; app INSERT revoked).
* API: `GET /knowledge-copilot/status|categories|search|articles/{slug}|health`, `POST /knowledge-copilot/resolve|feedback|reindex`. Legacy `/copilot/status` reports local mode; `POST /projects/{id}/copilot` → 410 `legacy_copilot_disabled`; history is read-only.
* Config: `ANTHROPIC_API_KEY` and `QSTUDIO_COPILOT_MODEL` removed from `Settings`. `features.copilot_mode = "local_knowledge"`.
* Upgrade: run `migrate up`; the API indexes `knowledge/` on start-up (or `python -m qstudio_api.knowledge`).

## Not in this increment

Milestones 2 (Azure Quantum), 3 (Braket Hybrid Jobs), 4 (GPU/cuQuantum), 5 (error mitigation and
benchmark exports), 6 (GitHub/GitLab sync and quantum CI), 7 (Python SDK, notebooks, VS Code),
8 (Parquet/manifests/S3 export, MLflow/W&B), 9 (SAML/OIDC SSO, SCIM, audit export, CMEK) and
10 (university/classroom layer) have **not been started**. The comparison report already reserves
the GPU and mitigated run classes and lists them as "not included".
