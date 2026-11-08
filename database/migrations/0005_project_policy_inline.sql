-- Project SELECT policy evaluated from the row's own columns.
-- A policy that looks the row up again through a STABLE function cannot see a row
-- inserted by the same statement, which breaks INSERT ... RETURNING.

CREATE FUNCTION app_is_project_member(p uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT EXISTS (SELECT 1 FROM project_members pm WHERE pm.project_id = p AND pm.user_id = app_user_id()
                   AND (pm.expires_at IS NULL OR pm.expires_at > now()))
$$;

DROP POLICY prj_select ON projects;
DROP POLICY prj_update ON projects;
DROP POLICY prj_delete ON projects;

CREATE POLICY prj_select ON projects FOR SELECT USING (
  (app_ws_access(workspace_id) AND (visibility <> 'private' OR owner_id = app_user_id() OR app_ws_admin(workspace_id)))
  OR app_is_project_member(id));
CREATE POLICY prj_update ON projects FOR UPDATE USING (
  (app_ws_access(workspace_id) AND (visibility <> 'private' OR owner_id = app_user_id() OR app_ws_admin(workspace_id)))
  OR app_is_project_member(id))
  WITH CHECK (app_ws_access(workspace_id) OR app_is_project_member(id));
CREATE POLICY prj_delete ON projects FOR DELETE USING (app_ws_admin(workspace_id) OR owner_id = app_user_id());
