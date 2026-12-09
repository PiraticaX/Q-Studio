-- Q-Studio v1.1 — trustworthy hardware execution (Milestones 0 and 1)
--
-- * Explicit result-retrieval state on execution jobs, separate from the lifecycle status.
--   A provider "completed" state never implies success: results must be retrieved,
--   normalised and stored first. Retrieval failure leaves the job in status 'unknown' with
--   result_state 'retrieval_failed' and the raw provider status retained.
-- * Submission guard (submission_started_at) so a job is never submitted to a provider twice.
-- * DB-driven provider polling (next_poll_at lease) instead of a worker blocking per job.
-- * Result-collection attempts (at most one in progress per job).
-- * Backend discovery and calibration snapshots (raw, timestamped, never synthesised).
-- * Provider-independent cost estimates (rate cards entered by workspace admins) and
--   workspace/project budgets enforced server-side before submission.
-- * Run provenance is immutable once a job leaves draft/validating.

-- ------------------------------------------------------------- execution jobs
ALTER TABLE execution_jobs
  ADD COLUMN result_state          text NOT NULL DEFAULT 'none'
                                   CHECK (result_state IN ('none','pending','collected','retrieval_failed')),
  ADD COLUMN provider_metadata     jsonb NOT NULL DEFAULT '{}',
  ADD COLUMN submission_started_at timestamptz,
  ADD COLUMN submitted_at          timestamptz,
  ADD COLUMN next_poll_at          timestamptz,
  ADD COLUMN poll_count            integer NOT NULL DEFAULT 0,
  ADD COLUMN collection_attempts   integer NOT NULL DEFAULT 0;

-- Existing successful jobs already have stored results.
UPDATE execution_jobs SET result_state = 'collected'
 WHERE status = 'succeeded' AND EXISTS (SELECT 1 FROM execution_results r WHERE r.job_id = execution_jobs.id);

CREATE INDEX execution_jobs_provider_poll_idx ON execution_jobs (next_poll_at)
  WHERE mode = 'provider' AND provider_job_id IS NOT NULL AND status IN ('submitted','running','collecting');

-- Provenance immutability. Columns that describe *what* was run and *where* are frozen once
-- the job is queued; the provider job id and execution environment are write-once.
CREATE FUNCTION app_guard_job_provenance() RETURNS trigger
LANGUAGE plpgsql SET search_path = public AS $$
BEGIN
  IF OLD.status NOT IN ('draft','validating') AND (
       NEW.spec IS DISTINCT FROM OLD.spec OR NEW.kind IS DISTINCT FROM OLD.kind
    OR NEW.source_hash IS DISTINCT FROM OLD.source_hash OR NEW.circuit_hash IS DISTINCT FROM OLD.circuit_hash
    OR NEW.source_file_path IS DISTINCT FROM OLD.source_file_path
    OR NEW.shots IS DISTINCT FROM OLD.shots OR NEW.seed IS DISTINCT FROM OLD.seed
    OR NEW.provider_id IS DISTINCT FROM OLD.provider_id OR NEW.backend IS DISTINCT FROM OLD.backend
    OR NEW.mode IS DISTINCT FROM OLD.mode OR NEW.project_id IS DISTINCT FROM OLD.project_id
    OR NEW.workspace_id IS DISTINCT FROM OLD.workspace_id OR NEW.organisation_id IS DISTINCT FROM OLD.organisation_id
    OR NEW.submitted_by IS DISTINCT FROM OLD.submitted_by OR NEW.created_at IS DISTINCT FROM OLD.created_at) THEN
    RAISE EXCEPTION 'execution job provenance is immutable once submitted' USING ERRCODE = '42501';
  END IF;
  IF OLD.provider_job_id IS NOT NULL AND NEW.provider_job_id IS DISTINCT FROM OLD.provider_job_id THEN
    RAISE EXCEPTION 'provider job id is write-once' USING ERRCODE = '42501';
  END IF;
  IF OLD.environment <> '{}'::jsonb AND NEW.environment IS DISTINCT FROM OLD.environment THEN
    RAISE EXCEPTION 'execution environment is write-once' USING ERRCODE = '42501';
  END IF;
  IF OLD.submission_started_at IS NOT NULL AND NEW.submission_started_at IS DISTINCT FROM OLD.submission_started_at THEN
    RAISE EXCEPTION 'submission marker is write-once' USING ERRCODE = '42501';
  END IF;
  IF (OLD.provider_metadata ? 'submission') AND
     (NEW.provider_metadata -> 'submission') IS DISTINCT FROM (OLD.provider_metadata -> 'submission') THEN
    RAISE EXCEPTION 'provider submission metadata is write-once' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER execution_jobs_provenance BEFORE UPDATE ON execution_jobs
  FOR EACH ROW EXECUTE FUNCTION app_guard_job_provenance();

-- Stored results are immutable (raw and normalised payloads are kept as produced).
CREATE FUNCTION app_guard_result_immutable() RETURNS trigger
LANGUAGE plpgsql SET search_path = public AS $$
BEGIN
  RAISE EXCEPTION 'execution results are immutable' USING ERRCODE = '42501';
END $$;

CREATE TRIGGER execution_results_immutable BEFORE UPDATE ON execution_results
  FOR EACH ROW EXECUTE FUNCTION app_guard_result_immutable();

-- ---------------------------------------------------- result collection attempts
CREATE TABLE result_collection_attempts (
    id            bigserial PRIMARY KEY,
    job_id        uuid NOT NULL REFERENCES execution_jobs(id) ON DELETE CASCADE,
    workspace_id  uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    attempt       integer NOT NULL,
    trigger_kind  text NOT NULL CHECK (trigger_kind IN ('automatic','user_retry')),
    requested_by  uuid REFERENCES users(id) ON DELETE SET NULL,
    worker_id     text,
    outcome       text NOT NULL DEFAULT 'in_progress'
                  CHECK (outcome IN ('in_progress','succeeded','failed','abandoned')),
    raw_status    text,
    error_code    text,
    error_message text,
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz,
    UNIQUE (job_id, attempt)
);
-- At most one collection in flight per job: duplicate collection is impossible at the database level.
CREATE UNIQUE INDEX result_collection_one_active ON result_collection_attempts (job_id) WHERE outcome = 'in_progress';

-- ------------------------------------------------ backend discovery & calibration
CREATE TABLE provider_backend_snapshots (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id   uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    credential_id  uuid NOT NULL REFERENCES provider_credentials(id) ON DELETE CASCADE,
    provider_id    text NOT NULL,
    backend_id     text NOT NULL,
    kind           text NOT NULL CHECK (kind IN ('discovery','calibration')),
    data           jsonb NOT NULL,        -- normalised fields; null = not reported by the provider
    raw            jsonb,                 -- provider payload with secrets removed
    retrieved_at   timestamptz NOT NULL DEFAULT now(),
    retrieved_by   uuid REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX provider_backend_snapshots_lookup
  ON provider_backend_snapshots (credential_id, kind, backend_id, retrieved_at DESC);

-- ------------------------------------------------------------- rate cards
-- Prices are entered by a workspace administrator from the provider's published pricing and
-- carry the source and effective date. Q-Studio never invents prices.
CREATE TABLE provider_rate_cards (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    provider_id     text NOT NULL,
    backend_pattern text NOT NULL DEFAULT '*',      -- exact backend id, or '*' for all backends
    currency        text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    per_task        numeric(18,6) NOT NULL DEFAULT 0 CHECK (per_task >= 0),
    per_shot        numeric(18,8) NOT NULL DEFAULT 0 CHECK (per_shot >= 0),
    per_second      numeric(18,6) NOT NULL DEFAULT 0 CHECK (per_second >= 0),
    source_url      text NOT NULL,
    effective_from  date NOT NULL,
    note            text NOT NULL DEFAULT '',
    created_by      uuid NOT NULL REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    archived_at     timestamptz
);
CREATE INDEX provider_rate_cards_lookup ON provider_rate_cards (workspace_id, provider_id) WHERE archived_at IS NULL;

-- ----------------------------------------------------------- cost estimates
CREATE TABLE cost_estimates (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id   uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    project_id     uuid REFERENCES projects(id) ON DELETE CASCADE,
    job_id         uuid REFERENCES execution_jobs(id) ON DELETE CASCADE,
    provider_id    text NOT NULL,
    backend        text NOT NULL,
    shots          integer NOT NULL,
    basis          text NOT NULL CHECK (basis IN ('provider_reported','rate_card','unavailable')),
    amount         numeric(18,6),         -- NULL when no estimate is available
    currency       text,
    rate_card_id   uuid REFERENCES provider_rate_cards(id) ON DELETE SET NULL,
    details        jsonb NOT NULL DEFAULT '{}',
    created_by     uuid REFERENCES users(id) ON DELETE SET NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    CHECK ((basis = 'unavailable') = (amount IS NULL))
);
CREATE UNIQUE INDEX cost_estimates_job_uq ON cost_estimates (job_id) WHERE job_id IS NOT NULL;

-- ------------------------------------------------------------------ budgets
CREATE TABLE budgets (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id      uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    project_id        uuid REFERENCES projects(id) ON DELETE CASCADE,
    name              text NOT NULL,
    amount_limit      numeric(18,2) NOT NULL CHECK (amount_limit >= 0),
    currency          text NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    period            text NOT NULL DEFAULT 'month' CHECK (period IN ('month','all_time')),
    hard_limit        boolean NOT NULL DEFAULT true,
    allow_unestimated boolean NOT NULL DEFAULT false,
    created_by        uuid NOT NULL REFERENCES users(id),
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    archived_at       timestamptz
);
CREATE INDEX budgets_scope ON budgets (workspace_id, project_id) WHERE archived_at IS NULL;

-- --------------------------------------------------------------------- RLS
ALTER TABLE result_collection_attempts ENABLE ROW LEVEL SECURITY;
CREATE POLICY rca_tenant ON result_collection_attempts USING (app_can_read_job(job_id)) WITH CHECK (app_can_read_job(job_id));

ALTER TABLE provider_backend_snapshots ENABLE ROW LEVEL SECURITY;
CREATE POLICY pbs_tenant ON provider_backend_snapshots USING (app_ws_access(workspace_id)) WITH CHECK (app_ws_access(workspace_id));

ALTER TABLE provider_rate_cards ENABLE ROW LEVEL SECURITY;
CREATE POLICY prc_tenant ON provider_rate_cards USING (app_ws_access(workspace_id)) WITH CHECK (app_ws_access(workspace_id));

ALTER TABLE cost_estimates ENABLE ROW LEVEL SECURITY;
CREATE POLICY ce_tenant ON cost_estimates
  USING (app_ws_access(workspace_id) OR (project_id IS NOT NULL AND app_can_read_project(project_id)))
  WITH CHECK (app_ws_access(workspace_id) OR (project_id IS NOT NULL AND app_can_read_project(project_id)));

ALTER TABLE budgets ENABLE ROW LEVEL SECURITY;
CREATE POLICY bud_tenant ON budgets
  USING (app_ws_access(workspace_id) OR (project_id IS NOT NULL AND app_can_read_project(project_id)))
  WITH CHECK (app_ws_access(workspace_id));

-- ------------------------------------------------------------ permissions
INSERT INTO permissions (id, description) VALUES
  ('budget.manage', 'Create and change hardware budgets and provider rate cards');
INSERT INTO role_permissions (role_id, permission_id) VALUES
  ('owner','budget.manage'), ('admin','budget.manage'), ('billing_admin','budget.manage');

-- ------------------------------------------------------------------ grants
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'qstudio_app') THEN
    GRANT SELECT, INSERT, UPDATE, DELETE ON result_collection_attempts, provider_backend_snapshots,
                                            provider_rate_cards, cost_estimates, budgets TO qstudio_app;
    GRANT USAGE, SELECT ON SEQUENCE result_collection_attempts_id_seq TO qstudio_app;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'qstudio_worker') THEN
    GRANT SELECT ON provider_backend_snapshots, provider_rate_cards, cost_estimates, budgets TO qstudio_worker;
    GRANT SELECT, INSERT, UPDATE ON result_collection_attempts TO qstudio_worker;
    GRANT USAGE, SELECT ON SEQUENCE result_collection_attempts_id_seq TO qstudio_worker;
    CREATE POLICY worker_result_collection_attempts ON result_collection_attempts TO qstudio_worker USING (true) WITH CHECK (true);
    CREATE POLICY worker_provider_backend_snapshots ON provider_backend_snapshots TO qstudio_worker USING (true) WITH CHECK (true);
    CREATE POLICY worker_provider_rate_cards ON provider_rate_cards TO qstudio_worker USING (true) WITH CHECK (true);
    CREATE POLICY worker_cost_estimates ON cost_estimates TO qstudio_worker USING (true) WITH CHECK (true);
    CREATE POLICY worker_budgets ON budgets TO qstudio_worker USING (true) WITH CHECK (true);
  END IF;
END $$;
