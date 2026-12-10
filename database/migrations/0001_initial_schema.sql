-- Q-Studio by QIRIS — initial schema
-- Applied by: python -m qstudio_api.db.migrate up   (as the schema owner role)

CREATE TABLE plans (
    id                  text PRIMARY KEY,
    name                text NOT NULL,
    description         text NOT NULL DEFAULT '',
    price_monthly_cents integer,            -- NULL = contact sales / configurable
    currency            text NOT NULL DEFAULT 'USD',
    entitlements        jsonb NOT NULL,
    sort_order          integer NOT NULL DEFAULT 0,
    active              boolean NOT NULL DEFAULT true,
    created_at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE roles (
    id          text PRIMARY KEY,
    name        text NOT NULL,
    description text NOT NULL,
    rank        integer NOT NULL UNIQUE
);

CREATE TABLE permissions (
    id          text PRIMARY KEY,
    description text NOT NULL
);

CREATE TABLE role_permissions (
    role_id       text NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    permission_id text NOT NULL REFERENCES permissions(id) ON DELETE CASCADE,
    PRIMARY KEY (role_id, permission_id)
);

-- --------------------------------------------------------------- identity
CREATE TABLE users (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email             text NOT NULL,
    password_hash     text,
    display_name      text NOT NULL,
    status            text NOT NULL DEFAULT 'unverified'
                      CHECK (status IN ('unverified','active','suspended','deactivated','deletion_pending','deleted')),
    email_verified_at timestamptz,
    google_sub        text UNIQUE,
    mfa_enabled       boolean NOT NULL DEFAULT false,
    mfa_secret_ciphertext bytea,
    failed_logins     integer NOT NULL DEFAULT 0,
    locked_until      timestamptz,
    is_platform_admin boolean NOT NULL DEFAULT false,
    last_login_at     timestamptz,
    created_at        timestamptz NOT NULL DEFAULT now(),
    updated_at        timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX users_email_lower_uq ON users (lower(email));

CREATE TABLE user_profiles (
    user_id            uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    organisation_name  text,
    category           text CHECK (category IN ('individual','student','educator','researcher','enterprise','government')),
    country            text,
    orcid              text,
    research_interests text,
    timezone           text NOT NULL DEFAULT 'UTC',
    updated_at         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE user_preferences (
    user_id           uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    theme             text NOT NULL DEFAULT 'dark' CHECK (theme IN ('dark','light','system')),
    default_framework text NOT NULL DEFAULT 'qiskit',
    default_shots     integer NOT NULL DEFAULT 1024 CHECK (default_shots BETWEEN 1 AND 1000000),
    editor_font_size  integer NOT NULL DEFAULT 13 CHECK (editor_font_size BETWEEN 10 AND 24),
    reduced_motion    boolean NOT NULL DEFAULT false,
    extra             jsonb NOT NULL DEFAULT '{}',
    updated_at        timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE consents (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind        text NOT NULL CHECK (kind IN ('terms','privacy','marketing','ai_data')),
    version     text NOT NULL,
    granted     boolean NOT NULL,
    source      text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX consents_user_idx ON consents (user_id);

CREATE TABLE sessions (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash    text NOT NULL UNIQUE,
    csrf_token    text NOT NULL,
    user_agent    text,
    ip            text,
    created_at    timestamptz NOT NULL DEFAULT now(),
    last_seen_at  timestamptz NOT NULL DEFAULT now(),
    expires_at    timestamptz NOT NULL,
    revoked_at    timestamptz
);
CREATE INDEX sessions_user_idx ON sessions (user_id) WHERE revoked_at IS NULL;

CREATE TABLE auth_tokens (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind        text NOT NULL CHECK (kind IN ('verify_email','reset_password','email_otp')),
    token_hash  text NOT NULL UNIQUE,
    expires_at  timestamptz NOT NULL,
    used_at     timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX auth_tokens_user_kind_idx ON auth_tokens (user_id, kind);

-- ------------------------------------------------------------- tenancy
CREATE TABLE organisations (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name        text NOT NULL,
    slug        text NOT NULL,
    kind        text NOT NULL DEFAULT 'team' CHECK (kind IN ('personal','team','institution','enterprise')),
    domain      text,
    region      text NOT NULL DEFAULT 'ap-south-1',
    created_by  uuid NOT NULL REFERENCES users(id),
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    deleted_at  timestamptz
);
CREATE UNIQUE INDEX organisations_slug_uq ON organisations (slug);

CREATE TABLE organisation_members (
    organisation_id uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role_id         text NOT NULL REFERENCES roles(id),
    status          text NOT NULL DEFAULT 'active' CHECK (status IN ('active','deactivated')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (organisation_id, user_id)
);
CREATE INDEX organisation_members_user_idx ON organisation_members (user_id);

CREATE TABLE workspaces (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    name            text NOT NULL,
    slug            text NOT NULL,
    kind            text NOT NULL DEFAULT 'team' CHECK (kind IN ('personal','team','institutional','enterprise')),
    description     text NOT NULL DEFAULT '',
    settings        jsonb NOT NULL DEFAULT '{}',
    created_by      uuid NOT NULL REFERENCES users(id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    deleted_at      timestamptz
);
CREATE UNIQUE INDEX workspaces_org_slug_uq ON workspaces (organisation_id, slug) WHERE deleted_at IS NULL;
CREATE INDEX workspaces_org_idx ON workspaces (organisation_id);

CREATE TABLE workspace_members (
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role_id      text NOT NULL REFERENCES roles(id),
    added_by     uuid REFERENCES users(id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, user_id)
);
CREATE INDEX workspace_members_user_idx ON workspace_members (user_id);

CREATE TABLE invitations (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    workspace_id    uuid REFERENCES workspaces(id) ON DELETE CASCADE,
    email           text NOT NULL,
    role_id         text NOT NULL REFERENCES roles(id),
    token_hash      text NOT NULL UNIQUE,
    invited_by      uuid NOT NULL REFERENCES users(id),
    status          text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','declined','revoked','expired')),
    expires_at      timestamptz NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    responded_at    timestamptz
);
CREATE INDEX invitations_email_idx ON invitations (lower(email)) WHERE status = 'pending';
CREATE INDEX invitations_ws_idx ON invitations (workspace_id);

CREATE TABLE api_keys (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    workspace_id uuid REFERENCES workspaces(id) ON DELETE CASCADE,
    name         text NOT NULL,
    prefix       text NOT NULL,
    key_hash     text NOT NULL UNIQUE,
    scopes       text[] NOT NULL DEFAULT '{}',
    created_at   timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz,
    last_used_at timestamptz,
    revoked_at   timestamptz
);
CREATE INDEX api_keys_user_idx ON api_keys (user_id);

-- ------------------------------------------------------------- projects
CREATE TABLE projects (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id    uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    owner_id        uuid NOT NULL REFERENCES users(id),
    name            text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
    description     text NOT NULL DEFAULT '',
    framework       text NOT NULL DEFAULT 'qiskit' CHECK (framework IN ('qiskit','pennylane','cirq','openqasm','python')),
    template        text NOT NULL DEFAULT 'blank',
    visibility      text NOT NULL DEFAULT 'workspace' CHECK (visibility IN ('private','workspace','organisation')),
    tags            text[] NOT NULL DEFAULT '{}',
    runtime         jsonb NOT NULL DEFAULT '{}',
    pinned          boolean NOT NULL DEFAULT false,
    current_version integer NOT NULL DEFAULT 0,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    archived_at     timestamptz,
    deleted_at      timestamptz
);
CREATE UNIQUE INDEX projects_ws_name_uq ON projects (workspace_id, lower(name)) WHERE deleted_at IS NULL;
CREATE INDEX projects_ws_updated_idx ON projects (workspace_id, updated_at DESC) WHERE deleted_at IS NULL;

CREATE TABLE project_members (
    project_id  uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    user_id     uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role_id     text NOT NULL REFERENCES roles(id),
    added_by    uuid REFERENCES users(id),
    expires_at  timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, user_id)
);
CREATE INDEX project_members_user_idx ON project_members (user_id);

CREATE TABLE project_files (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    path         text NOT NULL CHECK (length(path) BETWEEN 1 AND 512 AND path !~ '(^/|\.\./|^\.\.$|\\)'),
    content      text,                       -- text files up to the inline limit
    storage_key  text,                       -- object storage key for large/binary files
    mime_type    text NOT NULL DEFAULT 'text/plain',
    size_bytes   bigint NOT NULL DEFAULT 0,
    content_hash text NOT NULL,
    revision     integer NOT NULL DEFAULT 1, -- optimistic concurrency
    created_by   uuid NOT NULL REFERENCES users(id),
    updated_by   uuid NOT NULL REFERENCES users(id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    deleted_at   timestamptz,
    CHECK (content IS NOT NULL OR storage_key IS NOT NULL)
);
CREATE UNIQUE INDEX project_files_path_uq ON project_files (project_id, path) WHERE deleted_at IS NULL;

CREATE TABLE project_versions (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    version      integer NOT NULL,
    label        text NOT NULL DEFAULT '',
    snapshot     jsonb NOT NULL,             -- files (path, hash, content) and circuits
    snapshot_hash text NOT NULL,
    created_by   uuid NOT NULL REFERENCES users(id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (project_id, version)
);

CREATE TABLE circuits (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id       uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id     uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name             text NOT NULL,
    qsir             jsonb NOT NULL,
    source_framework text NOT NULL DEFAULT 'visual',
    content_hash     text NOT NULL,
    version          integer NOT NULL DEFAULT 1,
    created_by       uuid NOT NULL REFERENCES users(id),
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    deleted_at       timestamptz
);
CREATE INDEX circuits_project_idx ON circuits (project_id) WHERE deleted_at IS NULL;

CREATE TABLE circuit_versions (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    circuit_id   uuid NOT NULL REFERENCES circuits(id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    version      integer NOT NULL,
    qsir         jsonb NOT NULL,
    content_hash text NOT NULL,
    message      text NOT NULL DEFAULT '',
    author_id    uuid NOT NULL REFERENCES users(id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    UNIQUE (circuit_id, version)
);

-- --------------------------------------------------- experiments & jobs
CREATE TABLE experiments (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id           uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id         uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name                 text NOT NULL,
    description          text NOT NULL DEFAULT '',
    tags                 text[] NOT NULL DEFAULT '{}',
    parent_experiment_id uuid REFERENCES experiments(id) ON DELETE SET NULL,
    created_by           uuid NOT NULL REFERENCES users(id),
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX experiments_project_idx ON experiments (project_id, created_at DESC);

CREATE TABLE execution_jobs (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    experiment_id       uuid REFERENCES experiments(id) ON DELETE SET NULL,
    project_id          uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id        uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    organisation_id     uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    submitted_by        uuid NOT NULL REFERENCES users(id),
    kind                text NOT NULL CHECK (kind IN ('circuit','source','native','algorithm')),
    mode                text NOT NULL DEFAULT 'managed' CHECK (mode IN ('local','managed','provider')),
    provider_id         text NOT NULL DEFAULT 'qstudio_local',
    backend             text NOT NULL,
    framework           text,
    status              text NOT NULL DEFAULT 'queued'
                        CHECK (status IN ('draft','validating','queued','provisioning','compiling','submitted','running',
                                          'collecting','succeeded','failed','cancelled','timed_out','unknown')),
    raw_status          text,
    provider_job_id     text,
    idempotency_key     text,
    spec                jsonb NOT NULL,
    source_file_path    text,
    source_hash         text,
    circuit_hash        text,
    shots               integer NOT NULL DEFAULT 0,
    seed                bigint,
    timeout_seconds     integer NOT NULL DEFAULT 60,
    attempts            integer NOT NULL DEFAULT 0,
    worker_id           text,
    error_code          text,
    error_message       text,
    runtime_ms          double precision,
    resources           jsonb NOT NULL DEFAULT '{}',
    environment         jsonb NOT NULL DEFAULT '{}',
    parent_job_id       uuid REFERENCES execution_jobs(id) ON DELETE SET NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    started_at          timestamptz,
    finished_at         timestamptz,
    cancel_requested_at timestamptz,
    heartbeat_at        timestamptz
);
CREATE UNIQUE INDEX execution_jobs_idem_uq ON execution_jobs (submitted_by, idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX execution_jobs_queue_idx ON execution_jobs (created_at) WHERE status = 'queued';
CREATE INDEX execution_jobs_project_idx ON execution_jobs (project_id, created_at DESC);
CREATE INDEX execution_jobs_ws_idx ON execution_jobs (workspace_id, created_at DESC);

CREATE TABLE job_events (
    id           bigserial PRIMARY KEY,
    job_id       uuid NOT NULL REFERENCES execution_jobs(id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    ts           timestamptz NOT NULL DEFAULT now(),
    event_type   text NOT NULL,
    status       text,
    raw_status   text,
    message      text
);
CREATE INDEX job_events_job_idx ON job_events (job_id, id);

CREATE TABLE execution_results (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id         uuid NOT NULL UNIQUE REFERENCES execution_jobs(id) ON DELETE CASCADE,
    project_id     uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id   uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    schema_version integer NOT NULL DEFAULT 1,
    summary        jsonb NOT NULL,            -- small: counts, probabilities, metrics
    payload        jsonb,                     -- full document when below the inline limit
    storage_key    text,                      -- object storage for large payloads
    payload_hash   text NOT NULL,
    size_bytes     bigint NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX execution_results_project_idx ON execution_results (project_id, created_at DESC);

CREATE TABLE execution_logs (
    id           bigserial PRIMARY KEY,
    job_id       uuid NOT NULL REFERENCES execution_jobs(id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    ts           timestamptz NOT NULL DEFAULT now(),
    stream       text NOT NULL CHECK (stream IN ('stdout','stderr','system')),
    line         text NOT NULL
);
CREATE INDEX execution_logs_job_idx ON execution_logs (job_id, id);

CREATE TABLE visualisations (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    job_id       uuid REFERENCES execution_jobs(id) ON DELETE SET NULL,
    kind         text NOT NULL,
    title        text NOT NULL,
    config       jsonb NOT NULL,
    data_hash    text,
    theme_version text NOT NULL,
    created_by   uuid NOT NULL REFERENCES users(id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX visualisations_project_idx ON visualisations (project_id, updated_at DESC);

CREATE TABLE datasets (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    name         text NOT NULL,
    format       text NOT NULL CHECK (format IN ('csv','json')),
    columns      jsonb NOT NULL,
    row_count    integer NOT NULL,
    data         jsonb,
    storage_key  text,
    size_bytes   bigint NOT NULL,
    content_hash text NOT NULL,
    source_job_id uuid REFERENCES execution_jobs(id) ON DELETE SET NULL,
    created_by   uuid NOT NULL REFERENCES users(id),
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX datasets_project_idx ON datasets (project_id);

-- ---------------------------------------------------------- providers
CREATE TABLE quantum_providers (
    id          text PRIMARY KEY,
    name        text NOT NULL,
    paradigm    text NOT NULL,
    support     text NOT NULL CHECK (support IN ('native','adapter','experimental','read_only','unsupported')),
    catalogue   jsonb NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE provider_credentials (
    id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id          uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    owner_user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider_id           text NOT NULL REFERENCES quantum_providers(id),
    label                 text NOT NULL,
    public_fields         jsonb NOT NULL DEFAULT '{}',   -- non-secret fields (region, CRN)
    secret_ciphertext     bytea,                         -- AES-256-GCM envelope (local key store)
    secret_ref            text,                          -- external secret manager reference
    key_version           integer NOT NULL DEFAULT 1,
    status                text NOT NULL DEFAULT 'unverified' CHECK (status IN ('unverified','valid','invalid','revoked')),
    last_validated_at     timestamptz,
    last_validation_error text,
    created_at            timestamptz NOT NULL DEFAULT now(),
    rotated_at            timestamptz,
    revoked_at            timestamptz
);
CREATE INDEX provider_credentials_ws_idx ON provider_credentials (workspace_id);

CREATE TABLE backend_configurations (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    project_id   uuid REFERENCES projects(id) ON DELETE CASCADE,
    name         text NOT NULL,
    provider_id  text NOT NULL REFERENCES quantum_providers(id),
    backend      text NOT NULL,
    options      jsonb NOT NULL DEFAULT '{}',
    created_by   uuid NOT NULL REFERENCES users(id),
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- ------------------------------------------------ collaboration & events
CREATE TABLE comments (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    target_type  text NOT NULL CHECK (target_type IN ('project','file','circuit','experiment','job')),
    target_id    uuid,
    anchor       jsonb NOT NULL DEFAULT '{}',
    body         text NOT NULL CHECK (length(body) BETWEEN 1 AND 10000),
    parent_id    uuid REFERENCES comments(id) ON DELETE CASCADE,
    author_id    uuid NOT NULL REFERENCES users(id),
    resolved_at  timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    deleted_at   timestamptz
);
CREATE INDEX comments_project_idx ON comments (project_id, created_at);

CREATE TABLE project_activity (
    id           bigserial PRIMARY KEY,
    project_id   uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    actor_id     uuid REFERENCES users(id),
    action       text NOT NULL,
    details      jsonb NOT NULL DEFAULT '{}',
    ts           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX project_activity_project_idx ON project_activity (project_id, ts DESC);
CREATE INDEX project_activity_ws_idx ON project_activity (workspace_id, ts DESC);

CREATE TABLE notifications (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    workspace_id uuid REFERENCES workspaces(id) ON DELETE CASCADE,
    kind         text NOT NULL,
    title        text NOT NULL,
    body         text NOT NULL DEFAULT '',
    link         text,
    dedupe_key   text,
    read_at      timestamptz,
    archived_at  timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX notifications_user_idx ON notifications (user_id, created_at DESC);
CREATE UNIQUE INDEX notifications_dedupe_uq ON notifications (user_id, dedupe_key) WHERE dedupe_key IS NOT NULL;

CREATE TABLE audit_logs (
    id              bigserial PRIMARY KEY,
    ts              timestamptz NOT NULL DEFAULT now(),
    actor_user_id   uuid REFERENCES users(id) ON DELETE SET NULL,
    organisation_id uuid REFERENCES organisations(id) ON DELETE SET NULL,
    workspace_id    uuid REFERENCES workspaces(id) ON DELETE SET NULL,
    action          text NOT NULL,
    target_type     text,
    target_id       text,
    outcome         text NOT NULL DEFAULT 'success' CHECK (outcome IN ('success','failure','denied')),
    ip              text,
    user_agent      text,
    request_id      text,
    details         jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX audit_logs_ws_idx ON audit_logs (workspace_id, ts DESC);
CREATE INDEX audit_logs_org_idx ON audit_logs (organisation_id, ts DESC);
CREATE INDEX audit_logs_actor_idx ON audit_logs (actor_user_id, ts DESC);

-- ------------------------------------------------------------- billing
CREATE TABLE subscriptions (
    id                       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id          uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    plan_id                  text NOT NULL REFERENCES plans(id),
    status                   text NOT NULL CHECK (status IN ('active','trialing','incomplete','past_due','canceled')),
    seats                    integer NOT NULL DEFAULT 1 CHECK (seats >= 1),
    payment_provider         text NOT NULL DEFAULT 'none' CHECK (payment_provider IN ('none','stripe','razorpay','invoice')),
    provider_subscription_id text,
    current_period_start     timestamptz NOT NULL DEFAULT now(),
    current_period_end       timestamptz,
    cancel_at_period_end     boolean NOT NULL DEFAULT false,
    pending_plan_id          text REFERENCES plans(id),
    created_at               timestamptz NOT NULL DEFAULT now(),
    updated_at               timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX subscriptions_org_current_uq ON subscriptions (organisation_id) WHERE status <> 'canceled';

CREATE TABLE invoices (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    organisation_id     uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    subscription_id     uuid REFERENCES subscriptions(id) ON DELETE SET NULL,
    payment_provider    text NOT NULL,
    provider_invoice_id text,
    amount_cents        integer NOT NULL,
    currency            text NOT NULL,
    status              text NOT NULL CHECK (status IN ('draft','open','paid','void','uncollectible')),
    period_start        timestamptz,
    period_end          timestamptz,
    issued_at           timestamptz NOT NULL DEFAULT now(),
    paid_at             timestamptz,
    raw                 jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX invoices_org_idx ON invoices (organisation_id, issued_at DESC);

CREATE TABLE usage_records (
    id              bigserial PRIMARY KEY,
    organisation_id uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    workspace_id    uuid REFERENCES workspaces(id) ON DELETE SET NULL,
    user_id         uuid REFERENCES users(id) ON DELETE SET NULL,
    meter           text NOT NULL CHECK (meter IN ('jobs','simulation_seconds','storage_bytes','ai_calls','hardware_tasks')),
    quantity        numeric NOT NULL,
    job_id          uuid REFERENCES execution_jobs(id) ON DELETE SET NULL,
    recorded_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX usage_records_org_period_idx ON usage_records (organisation_id, meter, recorded_at);

-- -------------------------------------------------------------- copilot
CREATE TABLE copilot_messages (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id   uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role         text NOT NULL CHECK (role IN ('user','assistant')),
    content      text NOT NULL,
    context      jsonb NOT NULL DEFAULT '{}',
    provider     text,
    model        text,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX copilot_messages_project_idx ON copilot_messages (project_id, user_id, created_at);

-- updated_at maintenance
CREATE FUNCTION touch_updated_at() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['users','organisations','workspaces','projects','project_files','circuits',
                           'experiments','visualisations','comments','subscriptions','user_preferences','user_profiles']
  LOOP
    EXECUTE format('CREATE TRIGGER %I_touch BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION touch_updated_at()', t, t);
  END LOOP;
END $$;
