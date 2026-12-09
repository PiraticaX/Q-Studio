-- Q-Studio — tenant isolation with PostgreSQL Row-Level Security
--
-- Model
--   * The API connects as role qstudio_app (no BYPASSRLS). Every request runs in
--     a transaction that sets app.user_id (transaction-local).
--   * Tenant-owned tables have RLS enabled; policies admit rows only for
--     workspaces / projects the current user can access.
--   * Identity tables (users, sessions, auth_tokens, api_keys, preferences,
--     profiles, consents) are not tenant data; they are reachable only through
--     application code paths that filter by the authenticated user.
--   * The worker connects as qstudio_worker (BYPASSRLS) because it processes
--     jobs for all tenants; its grants are limited to execution tables.
--   * Helper functions are SECURITY DEFINER (owned by the schema owner, which
--     is not subject to RLS) and pin search_path.

CREATE FUNCTION app_user_id() RETURNS uuid LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;

CREATE FUNCTION app_is_org_member(org uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM organisation_members m
                 WHERE m.organisation_id = org AND m.user_id = app_user_id() AND m.status = 'active')
$$;

CREATE FUNCTION app_is_org_admin(org uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM organisation_members m
                 WHERE m.organisation_id = org AND m.user_id = app_user_id() AND m.status = 'active'
                   AND m.role_id IN ('owner','admin'))
$$;

CREATE FUNCTION app_org_created_by_me(org uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM organisations o WHERE o.id = org AND o.created_by = app_user_id())
$$;

CREATE FUNCTION app_ws_access(ws uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM workspace_members wm WHERE wm.workspace_id = ws AND wm.user_id = app_user_id())
      OR EXISTS (SELECT 1 FROM workspaces w
                 JOIN organisation_members om ON om.organisation_id = w.organisation_id
                 WHERE w.id = ws AND om.user_id = app_user_id() AND om.status = 'active'
                   AND om.role_id IN ('owner','admin'))
$$;

CREATE FUNCTION app_ws_admin(ws uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM workspace_members wm WHERE wm.workspace_id = ws AND wm.user_id = app_user_id()
                   AND wm.role_id IN ('owner','admin'))
      OR EXISTS (SELECT 1 FROM workspaces w
                 JOIN organisation_members om ON om.organisation_id = w.organisation_id
                 WHERE w.id = ws AND om.user_id = app_user_id() AND om.status = 'active'
                   AND om.role_id IN ('owner','admin'))
$$;

CREATE FUNCTION app_ws_created_by_me(ws uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM workspaces w WHERE w.id = ws AND w.created_by = app_user_id())
$$;

CREATE FUNCTION app_can_read_project(p uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (
      SELECT 1 FROM projects pr
      WHERE pr.id = p AND (
            (app_ws_access(pr.workspace_id) AND (pr.visibility <> 'private' OR pr.owner_id = app_user_id()
                                                 OR app_ws_admin(pr.workspace_id)))
         OR EXISTS (SELECT 1 FROM project_members pm
                    WHERE pm.project_id = pr.id AND pm.user_id = app_user_id()
                      AND (pm.expires_at IS NULL OR pm.expires_at > now()))))
$$;

CREATE FUNCTION app_has_project_in_ws(ws uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM project_members pm WHERE pm.workspace_id = ws AND pm.user_id = app_user_id()
                   AND (pm.expires_at IS NULL OR pm.expires_at > now()))
$$;

CREATE FUNCTION app_can_read_job(j uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM execution_jobs ej WHERE ej.id = j AND app_can_read_project(ej.project_id))
$$;

CREATE FUNCTION app_can_read_circuit(c uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM circuits ci WHERE ci.id = c AND app_can_read_project(ci.project_id))
$$;

-- Invitation acceptance: the invitee is not yet a member, so this runs as definer
-- after validating the token, expiry and the invitee's verified email.
CREATE FUNCTION app_accept_invitation(p_token_hash text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE inv invitations; me users;
BEGIN
  SELECT * INTO me FROM users WHERE id = app_user_id();
  IF me.id IS NULL OR me.status <> 'active' THEN RAISE EXCEPTION 'not authenticated' USING ERRCODE = '28000'; END IF;
  SELECT * INTO inv FROM invitations WHERE token_hash = p_token_hash FOR UPDATE;
  IF inv.id IS NULL OR inv.status <> 'pending' THEN RAISE EXCEPTION 'invitation not found' USING ERRCODE = 'P0002'; END IF;
  IF inv.expires_at < now() THEN
    UPDATE invitations SET status = 'expired' WHERE id = inv.id;
    RAISE EXCEPTION 'invitation expired' USING ERRCODE = 'P0003';
  END IF;
  IF lower(inv.email) <> lower(me.email) THEN RAISE EXCEPTION 'invitation is for a different email' USING ERRCODE = '42501'; END IF;
  INSERT INTO organisation_members (organisation_id, user_id, role_id)
       VALUES (inv.organisation_id, me.id, CASE WHEN inv.workspace_id IS NULL THEN inv.role_id ELSE 'viewer' END)
       ON CONFLICT (organisation_id, user_id) DO NOTHING;
  IF inv.workspace_id IS NOT NULL THEN
    INSERT INTO workspace_members (workspace_id, user_id, role_id, added_by)
         VALUES (inv.workspace_id, me.id, inv.role_id, inv.invited_by)
         ON CONFLICT (workspace_id, user_id) DO UPDATE SET role_id = EXCLUDED.role_id;
  END IF;
  UPDATE invitations SET status = 'accepted', responded_at = now() WHERE id = inv.id;
  RETURN coalesce(inv.workspace_id, inv.organisation_id);
END $$;

-- ------------------------------------------------------------ policies
ALTER TABLE organisations ENABLE ROW LEVEL SECURITY;
CREATE POLICY org_select ON organisations FOR SELECT USING (app_is_org_member(id) OR created_by = app_user_id());
CREATE POLICY org_insert ON organisations FOR INSERT WITH CHECK (created_by = app_user_id());
CREATE POLICY org_update ON organisations FOR UPDATE USING (app_is_org_admin(id));
CREATE POLICY org_delete ON organisations FOR DELETE USING (app_is_org_admin(id));

ALTER TABLE organisation_members ENABLE ROW LEVEL SECURITY;
CREATE POLICY om_select ON organisation_members FOR SELECT USING (app_is_org_member(organisation_id) OR user_id = app_user_id());
CREATE POLICY om_insert ON organisation_members FOR INSERT
  WITH CHECK (app_is_org_admin(organisation_id) OR (user_id = app_user_id() AND app_org_created_by_me(organisation_id)));
CREATE POLICY om_update ON organisation_members FOR UPDATE USING (app_is_org_admin(organisation_id));
CREATE POLICY om_delete ON organisation_members FOR DELETE USING (app_is_org_admin(organisation_id));

ALTER TABLE workspaces ENABLE ROW LEVEL SECURITY;
CREATE POLICY ws_select ON workspaces FOR SELECT
  USING (app_ws_access(id) OR app_has_project_in_ws(id) OR (created_by = app_user_id()));
CREATE POLICY ws_insert ON workspaces FOR INSERT
  WITH CHECK (created_by = app_user_id() AND app_is_org_member(organisation_id));
CREATE POLICY ws_update ON workspaces FOR UPDATE USING (app_ws_admin(id));
CREATE POLICY ws_delete ON workspaces FOR DELETE USING (app_ws_admin(id));

ALTER TABLE workspace_members ENABLE ROW LEVEL SECURITY;
CREATE POLICY wm_select ON workspace_members FOR SELECT USING (app_ws_access(workspace_id) OR user_id = app_user_id());
CREATE POLICY wm_insert ON workspace_members FOR INSERT
  WITH CHECK (app_ws_admin(workspace_id) OR (user_id = app_user_id() AND app_ws_created_by_me(workspace_id)));
CREATE POLICY wm_update ON workspace_members FOR UPDATE USING (app_ws_admin(workspace_id));
CREATE POLICY wm_delete ON workspace_members FOR DELETE USING (app_ws_admin(workspace_id) OR user_id = app_user_id());

ALTER TABLE invitations ENABLE ROW LEVEL SECURITY;
CREATE POLICY inv_all ON invitations
  USING (app_is_org_admin(organisation_id) OR (workspace_id IS NOT NULL AND app_ws_admin(workspace_id)))
  WITH CHECK (app_is_org_admin(organisation_id) OR (workspace_id IS NOT NULL AND app_ws_admin(workspace_id)));

ALTER TABLE projects ENABLE ROW LEVEL SECURITY;
CREATE POLICY prj_select ON projects FOR SELECT USING (app_can_read_project(id));
CREATE POLICY prj_insert ON projects FOR INSERT WITH CHECK (owner_id = app_user_id() AND app_ws_access(workspace_id));
CREATE POLICY prj_update ON projects FOR UPDATE USING (app_can_read_project(id)) WITH CHECK (app_ws_access(workspace_id) OR app_can_read_project(id));
CREATE POLICY prj_delete ON projects FOR DELETE USING (app_can_read_project(id));

-- Child tables keyed by project_id
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['project_members','project_files','project_versions','circuits','experiments',
                           'execution_jobs','execution_results','visualisations','datasets','comments','project_activity']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY %I ON %I USING (app_can_read_project(project_id)) WITH CHECK (app_can_read_project(project_id))',
                   t || '_tenant', t);
  END LOOP;
END $$;

ALTER TABLE circuit_versions ENABLE ROW LEVEL SECURITY;
CREATE POLICY cv_tenant ON circuit_versions USING (app_can_read_circuit(circuit_id)) WITH CHECK (app_can_read_circuit(circuit_id));

ALTER TABLE job_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY je_tenant ON job_events USING (app_can_read_job(job_id)) WITH CHECK (app_can_read_job(job_id));

ALTER TABLE execution_logs ENABLE ROW LEVEL SECURITY;
CREATE POLICY el_tenant ON execution_logs USING (app_can_read_job(job_id)) WITH CHECK (app_can_read_job(job_id));

ALTER TABLE copilot_messages ENABLE ROW LEVEL SECURITY;
CREATE POLICY cm_tenant ON copilot_messages
  USING (user_id = app_user_id() AND app_can_read_project(project_id))
  WITH CHECK (user_id = app_user_id() AND app_can_read_project(project_id));

ALTER TABLE provider_credentials ENABLE ROW LEVEL SECURITY;
CREATE POLICY pc_tenant ON provider_credentials
  USING (app_ws_access(workspace_id) AND (owner_user_id = app_user_id() OR app_ws_admin(workspace_id)))
  WITH CHECK (app_ws_access(workspace_id) AND (owner_user_id = app_user_id() OR app_ws_admin(workspace_id)));

ALTER TABLE backend_configurations ENABLE ROW LEVEL SECURITY;
CREATE POLICY bc_tenant ON backend_configurations USING (app_ws_access(workspace_id)) WITH CHECK (app_ws_access(workspace_id));

ALTER TABLE notifications ENABLE ROW LEVEL SECURITY;
CREATE POLICY nt_owner ON notifications USING (user_id = app_user_id()) WITH CHECK (user_id = app_user_id());

ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY;
CREATE POLICY al_select ON audit_logs FOR SELECT
  USING (actor_user_id = app_user_id()
         OR (organisation_id IS NOT NULL AND app_is_org_admin(organisation_id))
         OR (workspace_id IS NOT NULL AND app_ws_admin(workspace_id)));
CREATE POLICY al_insert ON audit_logs FOR INSERT WITH CHECK (true);

ALTER TABLE subscriptions ENABLE ROW LEVEL SECURITY;
CREATE POLICY sub_select ON subscriptions FOR SELECT USING (app_is_org_member(organisation_id));
CREATE POLICY sub_write ON subscriptions FOR INSERT WITH CHECK (app_is_org_admin(organisation_id));
CREATE POLICY sub_update ON subscriptions FOR UPDATE USING (app_is_org_admin(organisation_id));

ALTER TABLE invoices ENABLE ROW LEVEL SECURITY;
CREATE POLICY inv_select ON invoices FOR SELECT USING (app_is_org_member(organisation_id));

ALTER TABLE usage_records ENABLE ROW LEVEL SECURITY;
CREATE POLICY ur_select ON usage_records FOR SELECT USING (app_is_org_member(organisation_id));
CREATE POLICY ur_insert ON usage_records FOR INSERT WITH CHECK (app_is_org_member(organisation_id));

-- ---------------------------------------------------------------- grants
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'qstudio_app') THEN
    GRANT USAGE ON SCHEMA public TO qstudio_app;
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO qstudio_app;
    REVOKE UPDATE, DELETE ON audit_logs FROM qstudio_app;
    REVOKE INSERT, UPDATE, DELETE ON plans, roles, permissions, role_permissions, schema_migrations FROM qstudio_app;
    REVOKE INSERT, UPDATE, DELETE ON invoices FROM qstudio_app;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO qstudio_app;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'qstudio_worker') THEN
    GRANT USAGE ON SCHEMA public TO qstudio_worker;
    GRANT SELECT ON ALL TABLES IN SCHEMA public TO qstudio_worker;
    REVOKE SELECT ON users, sessions, auth_tokens, api_keys, provider_credentials FROM qstudio_worker;
    GRANT SELECT (id, email, display_name, status) ON users TO qstudio_worker;
    GRANT INSERT, UPDATE ON execution_jobs, job_events, execution_results, execution_logs, notifications,
                            usage_records, datasets TO qstudio_worker;
    GRANT INSERT ON audit_logs TO qstudio_worker;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO qstudio_worker;
  END IF;
END $$;
