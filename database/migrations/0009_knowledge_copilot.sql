-- Q-Studio v1.1 — Knowledge Copilot (fully local; no external model, no embeddings).
--
-- * Global knowledge articles indexed from the version-controlled `knowledge/` directory.
--   Search uses PostgreSQL full-text search (weighted tsvector + GIN). Articles are product
--   documentation, not tenant data: readable by authenticated users, written only by the indexer.
-- * Deterministic mappings for static-analysis diagnostics and job error codes.
-- * Minimal feedback (no question text, no project content) under RLS.
-- * Aggregate usage counters with no user, workspace or project identifiers.
-- * The former external-model conversations are kept, marked legacy and read-only.

CREATE TABLE knowledge_documents (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug            text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]{0,118}$'),
    title           text NOT NULL,
    category        text NOT NULL,
    summary         text NOT NULL,
    body            text NOT NULL,
    tags            text[] NOT NULL DEFAULT '{}',
    aliases         text[] NOT NULL DEFAULT '{}',
    keywords        text[] NOT NULL DEFAULT '{}',
    related_slugs   text[] NOT NULL DEFAULT '{}',
    source_path     text NOT NULL,
    source_type     text NOT NULL DEFAULT 'markdown' CHECK (source_type IN ('markdown')),
    product_version text NOT NULL,
    status          text NOT NULL DEFAULT 'verified' CHECK (status IN ('verified','draft','deprecated')),
    visibility      text NOT NULL DEFAULT 'authenticated' CHECK (visibility IN ('authenticated','admin')),
    content_hash    text NOT NULL,
    search_vector   tsvector NOT NULL,
    active          boolean NOT NULL DEFAULT true,
    content_updated date,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    deactivated_at  timestamptz
);
CREATE INDEX knowledge_documents_search ON knowledge_documents USING gin (search_vector);
CREATE INDEX knowledge_documents_active ON knowledge_documents (category, slug) WHERE active;
CREATE INDEX knowledge_documents_aliases ON knowledge_documents USING gin (aliases);
CREATE INDEX knowledge_documents_keywords ON knowledge_documents USING gin (keywords);

CREATE TABLE knowledge_document_links (
    document_id         uuid NOT NULL REFERENCES knowledge_documents(id) ON DELETE CASCADE,
    related_document_id uuid NOT NULL REFERENCES knowledge_documents(id) ON DELETE CASCADE,
    relation_type       text NOT NULL DEFAULT 'related',
    PRIMARY KEY (document_id, related_document_id)
);

CREATE TABLE knowledge_diagnostic_mappings (
    diagnostic_code      text NOT NULL,
    framework            text NOT NULL DEFAULT '*',
    document_slug        text NOT NULL,
    title                text NOT NULL,
    explanation_template text NOT NULL,
    convertible          text NOT NULL CHECK (convertible IN ('yes','no','partial')),
    runnable             text NOT NULL,
    supported_actions    jsonb NOT NULL DEFAULT '[]',
    alternatives         jsonb NOT NULL DEFAULT '[]',
    active               boolean NOT NULL DEFAULT true,
    content_hash         text NOT NULL,
    updated_at           timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (diagnostic_code, framework)
);

CREATE TABLE knowledge_job_error_mappings (
    error_code                text PRIMARY KEY,
    document_slug             text NOT NULL,
    title                     text NOT NULL,
    explanation_template      text NOT NULL,
    retry_policy              text NOT NULL CHECK (retry_policy IN ('safe_rerun','fix_then_rerun','check_provider_first',
                                                                    'retry_collection_only','not_applicable','contact_admin')),
    may_incur_provider_charge text NOT NULL CHECK (may_incur_provider_charge IN ('no','only_if_resubmitted','already_possible')),
    not_verified              text NOT NULL DEFAULT '',
    supported_actions         jsonb NOT NULL DEFAULT '[]',
    active                    boolean NOT NULL DEFAULT true,
    content_hash              text NOT NULL,
    updated_at                timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE knowledge_index_runs (
    id            bigserial PRIMARY KEY,
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz,
    trigger_kind  text NOT NULL CHECK (trigger_kind IN ('startup','cli','admin')),
    outcome       text NOT NULL DEFAULT 'running' CHECK (outcome IN ('running','succeeded','failed','unchanged')),
    documents     integer NOT NULL DEFAULT 0,
    inserted      integer NOT NULL DEFAULT 0,
    updated       integer NOT NULL DEFAULT 0,
    deactivated   integer NOT NULL DEFAULT 0,
    errors        jsonb NOT NULL DEFAULT '[]',
    bundle_hash   text
);

-- Minimal, private feedback: no question text, no project content.
CREATE TABLE knowledge_copilot_feedback (
    id            bigserial PRIMARY KEY,
    user_id       uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    workspace_id  uuid REFERENCES workspaces(id) ON DELETE SET NULL,
    response_kind text NOT NULL CHECK (response_kind ~ '^[A-Z_]{3,40}$'),
    document_slug text CHECK (document_slug ~ '^[a-z0-9][a-z0-9-]{0,118}$'),
    helpful       boolean NOT NULL,
    category      text CHECK (category IN ('incorrect','incomplete','not_relevant','hard_to_read','other')),
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX knowledge_copilot_feedback_report ON knowledge_copilot_feedback (document_slug, helpful, created_at);

-- Aggregate usage: deliberately no user/workspace/project/resource identifiers.
CREATE TABLE knowledge_usage_daily (
    day          date NOT NULL,
    intent       text NOT NULL,
    context_type text NOT NULL,
    matched      boolean NOT NULL,
    requests     bigint NOT NULL DEFAULT 0,
    latency_ms   bigint NOT NULL DEFAULT 0,
    PRIMARY KEY (day, intent, context_type, matched)
);

-- Legacy external-model conversations: kept, never sent anywhere again, read-only.
ALTER TABLE copilot_messages ADD COLUMN legacy boolean NOT NULL DEFAULT true;

-- --------------------------------------------------------------------- RLS
ALTER TABLE knowledge_copilot_feedback ENABLE ROW LEVEL SECURITY;
CREATE POLICY kcf_own ON knowledge_copilot_feedback
  USING (user_id = app_user_id()) WITH CHECK (user_id = app_user_id());

-- Aggregate feedback for the knowledge-health view: counts per article only (no user or workspace ids).
CREATE FUNCTION app_knowledge_feedback_summary() RETURNS TABLE (document_slug text, helpful bigint, unhelpful bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT f.document_slug, count(*) FILTER (WHERE f.helpful), count(*) FILTER (WHERE NOT f.helpful)
  FROM knowledge_copilot_feedback f WHERE f.document_slug IS NOT NULL GROUP BY f.document_slug
$$;
REVOKE ALL ON FUNCTION app_knowledge_feedback_summary() FROM PUBLIC;

-- ------------------------------------------------------------------ grants
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'qstudio_app') THEN
    -- The API indexes repository knowledge at startup / on admin request; no DELETE (deactivate instead).
    GRANT SELECT, INSERT, UPDATE ON knowledge_documents, knowledge_document_links, knowledge_diagnostic_mappings,
                                    knowledge_job_error_mappings, knowledge_index_runs, knowledge_usage_daily TO qstudio_app;
    GRANT DELETE ON knowledge_document_links TO qstudio_app;
    GRANT SELECT, INSERT ON knowledge_copilot_feedback TO qstudio_app;
    GRANT USAGE, SELECT ON SEQUENCE knowledge_index_runs_id_seq, knowledge_copilot_feedback_id_seq TO qstudio_app;
    REVOKE INSERT ON copilot_messages FROM qstudio_app;   -- legacy conversations are read-only
    GRANT EXECUTE ON FUNCTION app_knowledge_feedback_summary() TO qstudio_app;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'qstudio_worker') THEN
    REVOKE ALL ON knowledge_copilot_feedback FROM qstudio_worker;
  END IF;
END $$;
