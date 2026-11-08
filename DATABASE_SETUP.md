# Database setup

Q-Studio uses **PostgreSQL 16** as its system of record and also as its job queue. Tenant isolation is enforced *inside the database* through row-level security (RLS), on top of the API's permission checks.

## 1. Roles

| Role | Used by | Rights | Bypasses RLS? |
|---|---|---|---|
| `qstudio_owner` | migrations only | Owns the schema and all objects | Yes, as table owner (RLS is not forced). Never used by the running services |
| `qstudio_app` | API | `SELECT/INSERT/UPDATE/DELETE` on application tables, `EXECUTE` on helper functions | **No** |
| `qstudio_worker` | job worker | Narrow grants on job/result/log/notification/usage tables, read of provider credentials | **No**. Cross-tenant job access is granted by explicit `worker_*` policies (migration 0007) |
| superuser / RDS master | one-off bootstrap only | Creates the three roles and the database | — |

The roles should have three different passwords. `python -m qstudio_api.db.migrate verify` fails if `qstudio_app` or `qstudio_worker` is a superuser or has `BYPASSRLS`.

## 2. Local setup

```bash
# 1. roles + database (run once, as a superuser)
psql "postgresql://postgres:<superuser-pw>@127.0.0.1:5432/postgres" -v ON_ERROR_STOP=1 \
  -v owner_pw='<owner-pw>' -v app_pw='<app-pw>' -v worker_pw='<worker-pw>' \
  -f database/bootstrap/create_roles_and_database.sql
#   (equivalently: OWNER_PW=… APP_PW=… WORKER_PW=… make bootstrap-db ADMIN_DATABASE_URL=…)

# 2. connection strings in .env
DATABASE_URL=postgresql://qstudio_app:<app-pw>@127.0.0.1:5432/qstudio
WORKER_DATABASE_URL=postgresql://qstudio_worker:<worker-pw>@127.0.0.1:5432/qstudio
MIGRATION_DATABASE_URL=postgresql://qstudio_owner:<owner-pw>@127.0.0.1:5432/qstudio

# 3. schema
source scripts/dev-env.sh
make migrate          # python -m qstudio_api.db.migrate up
make migrate-status
make migrate-verify   # RLS enabled on every tenant table, no role bypasses RLS
```

`database/bootstrap/create_roles_and_database.sql` is for a fresh cluster. `python -m qstudio_api.db.bootstrap` is the idempotent equivalent: it creates or alters roles, creates the database if missing, and fixes schema ownership and grants. It reads `MASTER_DATABASE_URL` and `QSTUDIO_DB_{OWNER,APP,WORKER}_PASSWORD`, and is what the AWS `db-bootstrap` task runs. Both were executed against PostgreSQL 16 during the build.

Docker Compose performs all three steps automatically with the `db`, `db-init` and `migrate` services.

## 3. Migrations

| File | Contents |
|---|---|
| `0001_initial_schema.sql` | 40 tables: users, sessions, tokens, organisations, workspaces, members, invitations, API keys, projects, files, versions, circuits, experiments, jobs, events, results, logs, visualisations, datasets, providers, credentials, comments, activity, notifications, audit, subscriptions, invoices, usage, copilot messages, plans/roles/permissions |
| `0002_row_level_security.sql` | RLS enabled on every tenant table; `SECURITY DEFINER` helper functions (`app_user_id()`, `app_ws_access()`, `app_can_read_project()`, …); policies; grants |
| `0003_reference_data.sql` | Roles, permissions, role→permission map, plans. Paid plan prices are `NULL` until you configure them; the free plan is 0 |
| `0004_system_functions.sql` | `app_notify`, `app_apply_subscription`, `app_record_invoice`: narrow `SECURITY DEFINER` entry points for webhooks and the worker |
| `0005_project_policy_inline.sql` | Project read policy evaluated on the row's own columns (fixes `INSERT … RETURNING` visibility) |
| `0006_free_plan_seats.sql` | Free plan allows 3 seats |
| `0007_worker_policies.sql` | `worker_<table>` policies granting the worker role exactly the rows and columns it needs |

Rules:
- Migrations run in order, each in one transaction.
- Each file's SHA-256 is stored in `schema_migrations`, and an edited applied migration is refused. To change something, write a new migration.
- Migrations are forward-only. To roll back, restore a backup or snapshot, or write a compensating migration.

## 4. How tenant isolation works

1. Every API request that touches tenant data runs in `db.tx(user_id)`. That function executes `SELECT set_config('app.user_id', '<uuid>', true)` as the first statement of the transaction, so the setting is transaction-local and cannot leak between pooled connections.
2. Policies call helper functions such as `app_ws_access(workspace_id)`. These are `SECURITY DEFINER`, `STABLE`, with a fixed `search_path`, and answer "is the current user a member with access?" from the membership tables.
3. If application code forgets a permission check, the query returns no rows, or fails with `42501`, which the API maps to 403. Resources in another tenant return 404, not 403, so that their existence is not disclosed.
4. The API test suite verifies this from both sides: through manipulated HTTP requests (`tests/api/test_tenant_isolation.py`), and by connecting directly as `qstudio_app` with another user's `app.user_id`.

## 5. Job queue

`execution_jobs` doubles as the queue:
- Workers claim with `SELECT … FOR UPDATE SKIP LOCKED`, move the job to `running`, increment `attempts` and update `heartbeat_at` while it runs.
- A local job whose heartbeat stops, for example because its worker died, is marked `failed` with `error_code = 'worker_lost'`. It is never silently re-run: the user decides whether to rerun.
- Job events, logs and results are written by the worker under its policies.
- Clients watch progress via SSE, `GET /api/v1/jobs/{id}/events`.

## 6. Backups and retention

* **AWS:** RDS automated backups (retention 3/7/14 days for dev/staging/prod), deletion protection on staging and prod, and a final snapshot on destroy. Performance Insights and PostgreSQL logs go to CloudWatch, all encrypted with the platform KMS key.
* **Self-managed:** `pg_dump -Fc -d qstudio -U qstudio_owner > qstudio-$(date +%F).dump` daily, and test restores with `pg_restore -d qstudio_restore …`.
* Object storage (file blobs, exports, results) lives in S3 (versioned) or `var/objects`. Back it up together with the database: rows reference objects by key.

## 7. Amazon RDS notes

* `rds.force_ssl=1` is set in the parameter group, so connection strings must include `sslmode=require`. Prefer `sslmode=verify-full&sslrootcert=<global-bundle.pem>`, which the driver supports.
* The RDS master user cannot grant `BYPASSRLS`. That is why the worker uses policies instead (migration 0007).
* The database is in private subnets with `publicly_accessible = false`, and its security group admits only the API, worker and one-off task security groups. Run the bootstrap and migrations as ECS tasks inside the VPC ([AWS_DEPLOYMENT.md](AWS_DEPLOYMENT.md) §21–22), not from a laptop.

## 8. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Migration NNNN … checksum mismatch` | An applied file was edited. Revert it (`git checkout`) and add a new migration |
| `permission denied for table …` (42501) as the app | Missing grant in the migration, or the code path isn't inside `tx(user_id)` |
| Rows invisible right after insert | The policy depends on a `STABLE` function reading the same table. See 0005 and evaluate on the row's columns |
| `password authentication failed` | URL-encode special characters in passwords inside connection URLs |
| `migrate verify` FAIL on worker role | A role was created with `BYPASSRLS`. Run `ALTER ROLE qstudio_worker NOBYPASSRLS` |
