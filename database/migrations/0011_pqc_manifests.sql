-- Versioned, tamper-evident execution manifests. Private keys never live in DB.
CREATE TABLE execution_manifests (
    id                    uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id                uuid NOT NULL UNIQUE REFERENCES execution_jobs(id) ON DELETE CASCADE,
    project_id            uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    workspace_id          uuid NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    schema_version        integer NOT NULL DEFAULT 1,
    crypto_policy_version text NOT NULL DEFAULT '2026-12',
    manifest              jsonb NOT NULL,
    manifest_hash         text NOT NULL,
    signature_algorithm   text,
    key_id                text,
    signature             text,
    verification_status   text NOT NULL CHECK (verification_status IN ('verified','signed','unsigned','invalid','legacy')),
    created_at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX execution_manifests_workspace_idx ON execution_manifests (workspace_id, created_at DESC);
CREATE INDEX execution_manifests_project_idx ON execution_manifests (project_id, created_at DESC);

ALTER TABLE execution_manifests ENABLE ROW LEVEL SECURITY;
CREATE POLICY execution_manifests_tenant ON execution_manifests
  USING (app_ws_access(workspace_id))
  WITH CHECK (app_ws_access(workspace_id));

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'qstudio_app') THEN
    GRANT SELECT ON execution_manifests TO qstudio_app;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'qstudio_worker') THEN
    GRANT SELECT, INSERT, UPDATE ON execution_manifests TO qstudio_worker;
    CREATE POLICY execution_manifests_worker ON execution_manifests TO qstudio_worker
      USING (true) WITH CHECK (true);
  END IF;
END $$;
