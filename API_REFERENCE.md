# Q-Studio API reference

_Generated from the route registry by `scripts/gen_api_reference.py` — do not edit by hand._

Base URL: `https://<your-domain>` (local: `http://127.0.0.1:8000`). All endpoints return JSON.

## Conventions

* **Authentication** — browser sessions use the HttpOnly `qs_session` cookie; automation uses `Authorization: Bearer qsk_<key>` API keys (scoped: `read`, `write`, `jobs`, or `*`).
* **CSRF** — state-changing requests authenticated by session cookie must send `X-CSRF-Token` equal to the `csrf_token` returned by login/register/session. API-key requests are exempt.
* **Errors** — `{"error": {"code", "message", "details", "diagnostic_id"}}`; HTTP 401 unauthenticated, 403 forbidden/csrf/tenant policy, 404 not found (also returned for resources in other tenants), 409 conflict (e.g. stale file revision), 413 too large, 422 validation, 429 rate limited (with `Retry-After`).
* **Rate limits** — `auth` class endpoints use `QSTUDIO_AUTH_RATE_LIMIT_PER_MINUTE` per IP; others `QSTUDIO_RATE_LIMIT_PER_MINUTE`.
* Every response carries `X-Request-Id`; quote it (or `diagnostic_id`) when reporting problems.

## Worked example (API key)

```bash
export QS=https://<your-domain>  QS_KEY=qsk_<created in Settings → API keys>
# 1. convert Qiskit source to QSIR (fidelity label + diagnostics in the response)
curl -sS -H "Authorization: Bearer $QS_KEY" -H 'Content-Type: application/json' \
  -d '{"source": "from qiskit import QuantumCircuit\nqc = QuantumCircuit(2, 2)\nqc.h(0)\nqc.cx(0, 1)\nqc.measure([0, 1], [0, 1])"}' \
  $QS/api/v1/convert/code-to-circuit
# 2. submit a job with that QSIR to the local simulator
curl -sS -H "Authorization: Bearer $QS_KEY" -H 'Content-Type: application/json' \
  -d '{"kind": "circuit", "qsir": <circuit from step 1>, "shots": 4096, "seed": 7}' \
  $QS/api/v1/projects/<project-id>/jobs
# 3. poll status, then fetch the result (counts, probabilities, state views when simulated)
curl -sS -H "Authorization: Bearer $QS_KEY" $QS/api/v1/jobs/<job-id>
curl -sS -H "Authorization: Bearer $QS_KEY" $QS/api/v1/jobs/<job-id>/result
```

Job status values: `draft`, `validating`, `queued`, `provisioning`, `compiling`, `submitted`, `running`, `collecting` (active) and `succeeded`, `failed`, `cancelled`, `timed_out`, `unknown` (terminal). `GET /api/v1/jobs/{id}/events` streams status and log lines as Server-Sent Events.

## Index

* [Authentication](#authentication) — 17 endpoints
* [Account](#account) — 13 endpoints
* [Circuits & conversion](#circuits--conversion) — 12 endpoints
* [Jobs, results & experiments](#jobs-results--experiments) — 14 endpoints
* [Projects & files](#projects--files) — 24 endpoints
* [Providers, billing, import/export, Copilot](#providers-billing-importexport-copilot) — 19 endpoints
* [Studio (plots, datasets, algorithms, dashboard, health)](#studio-plots-datasets-algorithms-dashboard-health) — 16 endpoints
* [Organisations & workspaces](#organisations--workspaces) — 15 endpoints

## Authentication

### `POST /api/v1/auth/register`

* auth: public · rate class: `auth`

Request body (`RegisterBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `email` | string | yes |  |
| `password` | string | yes |  |
| `display_name` | string | yes | minLength=1, maxLength=120 |
| `country` | string \| null |  | default `null` |
| `organisation` | string \| null |  | default `null` |
| `category` | `individual` \| `student` \| `educator` \| `researcher` \| `enterprise` \| `government` |  | default `"individual"` |
| `accept_terms` | boolean | yes |  |
| `marketing_opt_in` | boolean |  | default `false` |

### `POST /api/v1/auth/login`

* auth: public · rate class: `auth`

Request body (`LoginBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `email` | string | yes |  |
| `password` | string | yes |  |
| `totp` | string \| null |  | default `null` |

### `POST /api/v1/auth/logout`

* auth: session or API key · CSRF required for sessions · allowed before email verification

### `POST /api/v1/auth/logout-all`

* auth: session or API key · CSRF required for sessions · allowed before email verification

### `GET /api/v1/auth/session`

* auth: optional

### `POST /api/v1/auth/verify-email`

* auth: public · rate class: `auth`

Request body (`TokenBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `token` | string | yes | minLength=10, maxLength=200 |

### `POST /api/v1/auth/resend-verification`

* auth: session or API key · CSRF required for sessions · rate class: `auth` · allowed before email verification

### `POST /api/v1/auth/forgot-password`

* auth: public · rate class: `auth`

Request body (`EmailBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `email` | string | yes |  |

### `POST /api/v1/auth/reset-password`

* auth: public · rate class: `auth`

Request body (`ResetBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `token` | string | yes | minLength=10, maxLength=200 |
| `password` | string | yes |  |

### `GET /api/v1/auth/sessions`

* auth: session or API key · allowed before email verification

### `DELETE /api/v1/auth/sessions/{session_id}`

* auth: session or API key · CSRF required for sessions · allowed before email verification

### `POST /api/v1/auth/mfa/setup`

* auth: session or API key · CSRF required for sessions

### `POST /api/v1/auth/mfa/enable`

* auth: session or API key · CSRF required for sessions

Request body (`CodeBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `code` | string | yes | minLength=6, maxLength=8 |

### `POST /api/v1/auth/mfa/disable`

* auth: session or API key · CSRF required for sessions

Request body (`DisableMfaBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `password` | string | yes |  |
| `code` | string | yes |  |

### `GET /api/v1/auth/oauth/google/start`

* auth: public · rate class: `auth`

### `GET /api/v1/auth/oauth/google/callback`

* auth: public · rate class: `auth`

### `GET /api/v1/dev/outbox`

* auth: public

## Account

### `GET /api/v1/me`

* auth: session or API key · allowed before email verification

### `PATCH /api/v1/me`

* auth: session or API key · CSRF required for sessions · allowed before email verification

Request body (`ProfileBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `display_name` | string \| null |  | default `null` |
| `organisation_name` | string \| null |  | default `null` |
| `category` | `individual` \| `student` \| `educator` \| `researcher` \| `enterprise` \| `government` \| null |  | default `null` |
| `country` | string \| null |  | default `null` |
| `orcid` | string \| null |  | default `null` |
| `research_interests` | string \| null |  | default `null` |
| `timezone` | string \| null |  | default `null` |

### `PUT /api/v1/me/preferences`

* auth: session or API key · CSRF required for sessions · allowed before email verification

Request body (`PrefsBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `theme` | `dark` \| `light` \| `system` \| null |  | default `null` |
| `default_framework` | `qiskit` \| `pennylane` \| `cirq` \| `openqasm` \| null |  | default `null` |
| `default_shots` | integer \| null |  | default `null` |
| `editor_font_size` | integer \| null |  | default `null` |
| `reduced_motion` | boolean \| null |  | default `null` |

### `POST /api/v1/me/password`

* auth: session or API key · CSRF required for sessions · rate class: `auth`

Request body (`PasswordBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `current_password` | string | yes |  |
| `new_password` | string | yes |  |

### `GET /api/v1/me/api-keys`

* auth: session or API key

### `POST /api/v1/me/api-keys`

* auth: session or API key · CSRF required for sessions

Request body (`ApiKeyBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `name` | string | yes | minLength=1, maxLength=80 |
| `scopes` | array |  | default `["read"]` |
| `expires_in_days` | integer \| null |  | default `90` |

### `DELETE /api/v1/me/api-keys/{key_id}`

* auth: session or API key · CSRF required for sessions

### `POST /api/v1/me/consents`

* auth: session or API key · CSRF required for sessions

Request body (`ConsentBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `kind` | `marketing` \| `ai_data` | yes |  |
| `granted` | boolean | yes |  |

### `GET /api/v1/me/export`

Personal data export (privacy right of access). Project content is exported per project.

* auth: session or API key

### `GET /api/v1/notifications`

* auth: session or API key

### `POST /api/v1/notifications/mark`

* auth: session or API key · CSRF required for sessions

Request body (`NotifBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `ids` | array \| null |  | default `null` |
| `action` | `read` \| `archive` |  | default `"read"` |

### `GET /api/v1/audit`

* auth: session or API key

### `POST /api/v1/contact`

* auth: public · rate class: `auth`

Request body (`ContactBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `name` | string | yes | minLength=1, maxLength=120 |
| `email` | string | yes | minLength=3, maxLength=320 |
| `organisation` | string |  | maxLength=200, default `""` |
| `message` | string | yes | minLength=1, maxLength=5000 |

## Circuits & conversion

### `GET /api/v1/gates`

* auth: optional

### `POST /api/v1/convert/code-to-circuit`

* auth: session or API key · CSRF required for sessions

Request body (`ConvertCodeBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `source` | string | yes | maxLength=2000000 |
| `framework` | `qiskit` \| `pennylane` \| `cirq` \| `openqasm` \| null |  | default `null` |

### `POST /api/v1/convert/circuit-to-code`

* auth: session or API key · CSRF required for sessions

Request body (`ConvertCircuitBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `qsir` | object | yes |  |
| `target` | `qiskit` \| `cirq` \| `pennylane` \| `openqasm2` \| `openqasm3` \| `qsir` | yes |  |

### `POST /api/v1/circuits/validate`

* auth: session or API key · CSRF required for sessions

Request body (`ValidateBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `qsir` | object | yes |  |

### `GET /api/v1/projects/{project_id}/circuits`

* auth: session or API key

### `POST /api/v1/projects/{project_id}/circuits`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

Request body (`CircuitBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `name` | string | yes | minLength=1, maxLength=120 |
| `qsir` | object \| null |  | default `null` |
| `source` | string \| null |  | default `null` |
| `framework` | string \| null |  | default `null` |

### `GET /api/v1/circuits/{circuit_id}`

* auth: session or API key

### `PUT /api/v1/circuits/{circuit_id}`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

Request body (`CircuitUpdate`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `qsir` | object | yes |  |
| `base_version` | integer | yes |  |
| `message` | string |  | maxLength=500, default `""` |
| `name` | string \| null |  | default `null` |

### `DELETE /api/v1/circuits/{circuit_id}`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

### `GET /api/v1/circuits/{circuit_id}/versions`

* auth: session or API key

### `GET /api/v1/circuits/{circuit_id}/versions/{version}`

* auth: session or API key

### `GET /api/v1/circuits/{circuit_id}/export`

* auth: session or API key

## Jobs, results & experiments

### `POST /api/v1/projects/{project_id}/jobs`

* auth: session or API key · CSRF required for sessions · API-key scope: `jobs`

Request body (`JobBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `kind` | `circuit` \| `source` \| `native` \| `algorithm` | yes |  |
| `circuit_id` | string \| null |  | default `null` |
| `qsir` | object \| null |  | default `null` |
| `source_path` | string \| null |  | default `null` |
| `source` | string \| null |  | default `null` |
| `framework` | `qiskit` \| `cirq` \| `pennylane` \| `openqasm` \| `python` \| null |  | default `null` |
| `algorithm_id` | string \| null |  | default `null` |
| `algorithm_params` | object |  |  |
| `provider_id` | string |  | default `"qstudio_local"` |
| `backend` | string |  | default `"statevector"` |
| `credential_id` | string \| null |  | default `null` |
| `shots` | integer |  | minimum=0, maximum=1000000, default `1024` |
| `seed` | integer \| null |  | default `null` |
| `noise` | object \| null |  | default `null` |
| `parameter_bindings` | object |  |  |
| `allow_partial` | boolean |  | default `false` |
| `experiment_id` | string \| null |  | default `null` |
| `experiment_name` | string \| null |  | default `null` |
| `idempotency_key` | string \| null |  | default `null` |
| `confirm_hardware` | boolean |  | default `false` |
| `timeout_seconds` | integer \| null |  | default `null` |

### `GET /api/v1/projects/{project_id}/jobs`

* auth: session or API key

### `GET /api/v1/jobs/{job_id}`

* auth: session or API key

### `GET /api/v1/jobs/{job_id}/result`

* auth: session or API key

### `GET /api/v1/jobs/{job_id}/logs`

* auth: session or API key

### `POST /api/v1/jobs/{job_id}/cancel`

* auth: session or API key · CSRF required for sessions · API-key scope: `jobs`

### `POST /api/v1/jobs/{job_id}/rerun`

* auth: session or API key · CSRF required for sessions · API-key scope: `jobs`

### `GET /api/v1/jobs/{job_id}/events`

SSE stream: emits `status`, `log` and `done` events until the job is terminal.

* auth: session or API key

### `GET /api/v1/jobs/{job_id}/export`

* auth: session or API key

### `GET /api/v1/projects/{project_id}/experiments`

* auth: session or API key

### `POST /api/v1/projects/{project_id}/experiments`

* auth: session or API key · CSRF required for sessions

Request body (`ExperimentBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `name` | string | yes | minLength=1, maxLength=200 |
| `description` | string |  | maxLength=10000, default `""` |
| `tags` | array |  |  |
| `parent_experiment_id` | string \| null |  | default `null` |

### `GET /api/v1/experiments/{experiment_id}`

* auth: session or API key

### `PATCH /api/v1/experiments/{experiment_id}`

* auth: session or API key · CSRF required for sessions

Request body (`ExperimentPatch`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `name` | string \| null |  | default `null` |
| `description` | string \| null |  | default `null` |
| `tags` | array \| null |  | default `null` |

### `GET /api/v1/compare`

* auth: session or API key

## Projects & files

### `GET /api/v1/projects`

* auth: session or API key

### `POST /api/v1/projects`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

Request body (`ProjectBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `workspace_id` | string | yes |  |
| `name` | string | yes | minLength=1, maxLength=120 |
| `description` | string |  | maxLength=10000, default `""` |
| `template` | `blank` \| `qiskit` \| `pennylane` \| `cirq` \| `openqasm` \| `python` |  | default `"qiskit"` |
| `visibility` | `private` \| `workspace` \| `organisation` |  | default `"workspace"` |
| `tags` | array |  | maxItems=20 |

### `GET /api/v1/projects/{project_id}`

* auth: session or API key

### `PATCH /api/v1/projects/{project_id}`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

Request body (`ProjectPatch`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `name` | string \| null |  | default `null` |
| `description` | string \| null |  | default `null` |
| `visibility` | `private` \| `workspace` \| `organisation` \| null |  | default `null` |
| `tags` | array \| null |  | default `null` |
| `pinned` | boolean \| null |  | default `null` |
| `framework` | `qiskit` \| `cirq` \| `pennylane` \| `openqasm` \| `python` \| null |  | default `null` |

### `POST /api/v1/projects/{project_id}/archive`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

### `POST /api/v1/projects/{project_id}/restore`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

### `DELETE /api/v1/projects/{project_id}`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

### `POST /api/v1/projects/{project_id}/duplicate`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

Request body (`DuplicateBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `name` | string \| null |  | default `null` |
| `workspace_id` | string \| null |  | default `null` |

### `GET /api/v1/project-templates`

* auth: optional

### `GET /api/v1/projects/{project_id}/files`

* auth: session or API key

### `GET /api/v1/projects/{project_id}/file`

* auth: session or API key

### `PUT /api/v1/projects/{project_id}/file`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

Request body (`FileBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `path` | string | yes |  |
| `content` | string |  | maxLength=30000000, default `""` |
| `encoding` | `utf-8` \| `base64` |  | default `"utf-8"` |
| `base_revision` | integer \| null |  | default `null` |

### `POST /api/v1/projects/{project_id}/file/rename`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

Request body (`RenameBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `new_path` | string | yes |  |

### `DELETE /api/v1/projects/{project_id}/file`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

### `GET /api/v1/projects/{project_id}/search`

* auth: session or API key

### `GET /api/v1/projects/{project_id}/versions`

* auth: session or API key

### `POST /api/v1/projects/{project_id}/versions`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

Request body (`VersionBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `label` | string |  | maxLength=200, default `""` |

### `POST /api/v1/projects/{project_id}/versions/{version}/restore`

* auth: session or API key · CSRF required for sessions · API-key scope: `write`

### `POST /api/v1/projects/{project_id}/members`

* auth: session or API key · CSRF required for sessions

Request body (`ShareBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `email` | string | yes |  |
| `role` | `researcher` \| `developer` \| `viewer` |  | default `"viewer"` |
| `expires_in_days` | integer \| null |  | default `null` |

### `DELETE /api/v1/projects/{project_id}/members/{user_id}`

* auth: session or API key · CSRF required for sessions

### `GET /api/v1/projects/{project_id}/comments`

* auth: session or API key

### `POST /api/v1/projects/{project_id}/comments`

* auth: session or API key · CSRF required for sessions

Request body (`CommentBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `body` | string | yes | minLength=1, maxLength=10000 |
| `target_type` | `project` \| `file` \| `circuit` \| `experiment` \| `job` |  | default `"project"` |
| `target_id` | string \| null |  | default `null` |
| `anchor` | object |  |  |
| `parent_id` | string \| null |  | default `null` |

### `DELETE /api/v1/projects/{project_id}/comments/{comment_id}`

* auth: session or API key · CSRF required for sessions

### `GET /api/v1/projects/{project_id}/activity`

* auth: session or API key

## Providers, billing, import/export, Copilot

### `GET /api/v1/providers`

* auth: optional

### `GET /api/v1/providers/qstudio_local/backends`

* auth: optional

### `GET /api/v1/workspaces/{ws_id}/provider-connections`

* auth: session or API key

### `POST /api/v1/workspaces/{ws_id}/provider-connections`

* auth: session or API key · CSRF required for sessions

Request body (`CredentialBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `provider_id` | string | yes |  |
| `label` | string | yes | minLength=1, maxLength=120 |
| `fields` | object | yes |  |

### `POST /api/v1/provider-connections/{cred_id}/validate`

* auth: session or API key · CSRF required for sessions

### `GET /api/v1/provider-connections/{cred_id}/backends`

* auth: session or API key

### `POST /api/v1/provider-connections/{cred_id}/rotate`

* auth: session or API key · CSRF required for sessions

Request body (`RotateBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `fields` | object | yes |  |

### `DELETE /api/v1/provider-connections/{cred_id}`

* auth: session or API key · CSRF required for sessions

### `GET /api/v1/plans`

* auth: optional

### `GET /api/v1/organisations/{org_id}/billing`

* auth: session or API key

### `POST /api/v1/organisations/{org_id}/billing/change-plan`

* auth: session or API key · CSRF required for sessions

Request body (`PlanChangeBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `plan_id` | `free` \| `individual` \| `researcher` \| `institution` \| `enterprise` | yes |  |

### `POST /api/v1/billing/webhooks/stripe`

* auth: public

### `POST /api/v1/billing/webhooks/razorpay`

* auth: public

### `GET /api/v1/projects/{project_id}/export`

* auth: session or API key

### `POST /api/v1/projects/import`

* auth: session or API key · CSRF required for sessions

Request body (`ImportBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `workspace_id` | string | yes |  |
| `archive_base64` | string | yes | maxLength=30000000 |
| `name` | string \| null |  | default `null` |

### `GET /api/v1/copilot/status`

* auth: session or API key

### `GET /api/v1/projects/{project_id}/copilot`

* auth: session or API key

### `DELETE /api/v1/projects/{project_id}/copilot`

* auth: session or API key · CSRF required for sessions

### `POST /api/v1/projects/{project_id}/copilot`

* auth: session or API key · CSRF required for sessions

Request body (`CopilotBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `message` | string | yes | minLength=1, maxLength=8000 |
| `context` | object |  |  |

## Studio (plots, datasets, algorithms, dashboard, health)

### `GET /api/v1/projects/{project_id}/plots`

* auth: session or API key

### `POST /api/v1/projects/{project_id}/plots`

* auth: session or API key · CSRF required for sessions

Request body (`PlotBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `title` | string | yes | minLength=1, maxLength=200 |
| `kind` | `line` \| `bar` \| `scatter` \| `histogram` \| `heatmap` \| `surface` \| `scatter3d` \| `probability` \| `convergence` \| `comparison` \| `bloch` \| `qsphere` \| `density` |  | default `"line"` |
| `config` | object | yes |  |
| `job_id` | string \| null |  | default `null` |

### `PUT /api/v1/plots/{plot_id}`

* auth: session or API key · CSRF required for sessions

Request body (`PlotBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `title` | string | yes | minLength=1, maxLength=200 |
| `kind` | `line` \| `bar` \| `scatter` \| `histogram` \| `heatmap` \| `surface` \| `scatter3d` \| `probability` \| `convergence` \| `comparison` \| `bloch` \| `qsphere` \| `density` |  | default `"line"` |
| `config` | object | yes |  |
| `job_id` | string \| null |  | default `null` |

### `GET /api/v1/plots/{plot_id}`

* auth: session or API key

### `DELETE /api/v1/plots/{plot_id}`

* auth: session or API key · CSRF required for sessions

### `GET /api/v1/projects/{project_id}/datasets`

* auth: session or API key

### `POST /api/v1/projects/{project_id}/datasets`

* auth: session or API key · CSRF required for sessions

Request body (`DatasetBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `name` | string | yes | minLength=1, maxLength=200 |
| `format` | `csv` \| `json` |  | default `"csv"` |
| `content` | string | yes | maxLength=10000000 |

### `POST /api/v1/projects/{project_id}/datasets/from-job`

* auth: session or API key · CSRF required for sessions

Request body (`FromJobBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `job_id` | string | yes |  |
| `name` | string \| null |  | default `null` |

### `GET /api/v1/datasets/{dataset_id}`

* auth: session or API key

### `DELETE /api/v1/datasets/{dataset_id}`

* auth: session or API key · CSRF required for sessions

### `GET /api/v1/algorithms`

* auth: optional

### `POST /api/v1/algorithms/{algo_id}/build`

* auth: session or API key · CSRF required for sessions

Request body (`BuildBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `params` | object |  |  |

### `POST /api/v1/algorithms/{algo_id}/clone`

* auth: session or API key · CSRF required for sessions

Request body (`CloneBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `workspace_id` | string | yes |  |
| `params` | object |  |  |
| `name` | string \| null |  | default `null` |

### `GET /api/v1/dashboard`

* auth: session or API key

### `GET /healthz`

* auth: public

### `GET /readyz`

* auth: public

## Organisations & workspaces

### `GET /api/v1/organisations`

* auth: session or API key

### `POST /api/v1/organisations`

* auth: session or API key · CSRF required for sessions

Request body (`OrgBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `name` | string | yes | minLength=2, maxLength=120 |
| `kind` | `team` \| `institution` \| `enterprise` |  | default `"team"` |
| `domain` | string \| null |  | default `null` |

### `GET /api/v1/organisations/{org_id}`

* auth: session or API key

### `PATCH /api/v1/organisations/{org_id}/members/{user_id}`

* auth: session or API key · CSRF required for sessions

Request body (`RoleBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `role` | `owner` \| `admin` \| `researcher` \| `developer` \| `viewer` \| `billing_admin` | yes |  |

### `POST /api/v1/organisations/{org_id}/members/{user_id}/deactivate`

* auth: session or API key · CSRF required for sessions

### `GET /api/v1/workspaces`

* auth: session or API key

### `POST /api/v1/workspaces`

* auth: session or API key · CSRF required for sessions

Request body (`WorkspaceBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `organisation_id` | string | yes |  |
| `name` | string | yes | minLength=1, maxLength=120 |
| `description` | string |  | maxLength=2000, default `""` |
| `kind` | `team` \| `institutional` \| `enterprise` |  | default `"team"` |

### `GET /api/v1/workspaces/{ws_id}`

* auth: session or API key

### `PATCH /api/v1/workspaces/{ws_id}`

* auth: session or API key · CSRF required for sessions

Request body (`WorkspacePatch`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `name` | string \| null |  | default `null` |
| `description` | string \| null |  | default `null` |
| `settings` | object \| null |  | default `null` |

### `DELETE /api/v1/workspaces/{ws_id}`

* auth: session or API key · CSRF required for sessions

### `PATCH /api/v1/workspaces/{ws_id}/members/{user_id}`

* auth: session or API key · CSRF required for sessions

Request body (`RoleBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `role` | `owner` \| `admin` \| `researcher` \| `developer` \| `viewer` \| `billing_admin` | yes |  |

### `DELETE /api/v1/workspaces/{ws_id}/members/{user_id}`

* auth: session or API key · CSRF required for sessions

### `POST /api/v1/workspaces/{ws_id}/invitations`

* auth: session or API key · CSRF required for sessions · rate class: `auth`

Request body (`InviteBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `email` | string | yes |  |
| `role` | `owner` \| `admin` \| `researcher` \| `developer` \| `viewer` \| `billing_admin` |  | default `"developer"` |

### `DELETE /api/v1/workspaces/{ws_id}/invitations/{inv_id}`

* auth: session or API key · CSRF required for sessions

### `POST /api/v1/invitations/accept`

* auth: session or API key · CSRF required for sessions · rate class: `auth`

Request body (`AcceptBody`):

| Field | Type | Required | Constraints / default |
|---|---|---|---|
| `token` | string | yes | minLength=10, maxLength=200 |

_130 endpoints._

