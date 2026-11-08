"""Authorisation: role → permission checks at workspace and project level.

PostgreSQL RLS guarantees tenant isolation (a user can never read another
tenant's rows).  This module adds *role* semantics inside a tenant: e.g. a
Viewer can read a project but cannot edit it or run jobs.
"""
from __future__ import annotations

import uuid
from typing import Any

from ..db import Tx
from ..http import ApiError, forbidden, not_found

ROLE_RANK = {"owner": 100, "admin": 90, "billing_admin": 70, "researcher": 60, "developer": 50, "viewer": 10}
_PERM_CACHE: dict[str, set[str]] = {}


def role_permissions(t: Tx, role: str) -> set[str]:
    if not _PERM_CACHE:
        for r in t.fetch("SELECT role_id, permission_id FROM role_permissions"):
            _PERM_CACHE.setdefault(r["role_id"], set()).add(r["permission_id"])
    return _PERM_CACHE.get(role, set())


def workspace_role(t: Tx, user_id: uuid.UUID, workspace_id: uuid.UUID) -> str | None:
    row = t.fetchone("""SELECT wm.role_id FROM workspace_members wm WHERE wm.workspace_id = $1 AND wm.user_id = $2""",
                     workspace_id, user_id)
    org = t.fetchone("""SELECT om.role_id FROM workspaces w JOIN organisation_members om ON om.organisation_id = w.organisation_id
                        WHERE w.id = $1 AND om.user_id = $2 AND om.status = 'active' AND om.role_id IN ('owner','admin')""",
                     workspace_id, user_id)
    roles = [r["role_id"] for r in (row, org) if r]
    return max(roles, key=lambda r: ROLE_RANK[r]) if roles else None


def require_workspace(t: Tx, user_id: uuid.UUID, workspace_id: uuid.UUID, perm: str = "project.read") -> dict[str, Any]:
    ws = t.fetchone("SELECT * FROM workspaces WHERE id = $1 AND deleted_at IS NULL", workspace_id)
    if ws is None:
        raise not_found("Workspace")  # RLS hides other tenants' workspaces: indistinguishable from missing
    role = workspace_role(t, user_id, workspace_id)
    if role is None or perm not in role_permissions(t, role):
        raise forbidden()
    ws["my_role"] = role
    return ws


def project_role(t: Tx, user_id: uuid.UUID, project: dict) -> str | None:
    ws_role = workspace_role(t, user_id, project["workspace_id"])
    pm = t.fetchone("""SELECT role_id FROM project_members WHERE project_id = $1 AND user_id = $2
                       AND (expires_at IS NULL OR expires_at > now())""", project["id"], user_id)
    roles = [r for r in (ws_role, pm["role_id"] if pm else None) if r]
    if project["owner_id"] == user_id:
        roles.append("owner")
    return max(roles, key=lambda r: ROLE_RANK[r]) if roles else None


def require_project(t: Tx, user_id: uuid.UUID, project_id: uuid.UUID, perm: str = "project.read",
                    allow_archived: bool = True) -> dict[str, Any]:
    p = t.fetchone("SELECT * FROM projects WHERE id = $1 AND deleted_at IS NULL", project_id)
    if p is None:
        raise not_found("Project")
    role = project_role(t, user_id, p)
    if role is None or perm not in role_permissions(t, role):
        raise forbidden()
    if p["archived_at"] is not None and not allow_archived and perm != "project.read":
        raise ApiError(409, "project_archived", "Project is archived; restore it before making changes")
    p["my_role"] = role
    p["my_permissions"] = sorted(role_permissions(t, role))
    return p


def require_org_admin(t: Tx, user_id: uuid.UUID, org_id: uuid.UUID, billing: bool = False) -> dict:
    row = t.fetchone("""SELECT o.*, om.role_id AS my_role FROM organisations o JOIN organisation_members om
                        ON om.organisation_id = o.id WHERE o.id = $1 AND om.user_id = $2 AND om.status = 'active'""",
                     org_id, user_id)
    if row is None:
        raise not_found("Organisation")
    allowed = {"owner", "admin"} | ({"billing_admin"} if billing else set())
    if row["my_role"] not in allowed:
        raise forbidden()
    return row
