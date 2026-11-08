"""Organisations, workspaces, members, roles and invitations."""
from __future__ import annotations

import secrets
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ..http import ApiError, Ctx, api, forbidden, not_found
from ..security import new_token, token_hash
from ..services import email as mail
from ..services.access import ROLE_RANK, require_org_admin, require_workspace, workspace_role
from ..services.billing import org_plan, usage_summary
from ..services.events import audit, notify
from .auth import _email, slugify

Role = Literal["owner", "admin", "researcher", "developer", "viewer", "billing_admin"]


class OrgBody(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    kind: Literal["team", "institution", "enterprise"] = "team"
    domain: str | None = Field(default=None, max_length=255)


class WorkspaceBody(BaseModel):
    organisation_id: str
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    kind: Literal["team", "institutional", "enterprise"] = "team"


class WorkspacePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    settings: dict | None = None


class InviteBody(BaseModel):
    email: str
    role: Role = "developer"
    _v = field_validator("email")(_email)


class RoleBody(BaseModel):
    role: Role


@api("GET", "/api/v1/organisations")
def list_orgs(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        orgs = t.fetch("""SELECT o.*, om.role_id AS my_role FROM organisations o
                          JOIN organisation_members om ON om.organisation_id = o.id
                          WHERE om.user_id = $1 AND om.status = 'active' AND o.deleted_at IS NULL ORDER BY o.kind, o.name""",
                       ctx.user_id)
        for o in orgs:
            p = org_plan(t, o["id"])
            o["plan"] = {"id": p["plan_id"], "name": p["plan_name"], "status": p["status"]}
    return {"organisations": orgs}


@api("POST", "/api/v1/organisations", body=OrgBody)
def create_org(ctx: Ctx):
    b: OrgBody = ctx.body
    with ctx.tx() as t:
        oid = t.fetchval("""INSERT INTO organisations (name, slug, kind, domain, created_by) VALUES ($1,$2,$3,$4,$5) RETURNING id""",
                         b.name, f"{slugify(b.name)}-{secrets.token_hex(3)}", b.kind, b.domain, ctx.user_id)
        t.execute("INSERT INTO organisation_members (organisation_id, user_id, role_id) VALUES ($1,$2,'owner')", oid, ctx.user_id)
        t.execute("INSERT INTO subscriptions (organisation_id, plan_id, status) VALUES ($1,'free','active')", oid)
        ws = t.fetchval("""INSERT INTO workspaces (organisation_id, name, slug, kind, created_by) VALUES ($1,$2,'general','team',$3)
                           RETURNING id""", oid, "General", ctx.user_id)
        t.execute("INSERT INTO workspace_members (workspace_id, user_id, role_id, added_by) VALUES ($1,$2,'owner',$2)", ws, ctx.user_id)
        audit(t, ctx, "org.created", target_type="organisation", target_id=oid, organisation_id=oid)
    return {"id": oid, "default_workspace_id": ws}


@api("GET", "/api/v1/organisations/{org_id}")
def get_org(ctx: Ctx):
    oid = ctx.uuid_param("org_id")
    with ctx.tx(readonly=True) as t:
        o = t.fetchone("""SELECT o.*, om.role_id AS my_role FROM organisations o JOIN organisation_members om
                          ON om.organisation_id = o.id AND om.user_id = $2 WHERE o.id = $1""", oid, ctx.user_id)
        if not o:
            raise not_found("Organisation")
        members = t.fetch("""SELECT u.id, u.email, u.display_name, om.role_id, om.status, om.created_at
                             FROM organisation_members om JOIN users u ON u.id = om.user_id WHERE om.organisation_id = $1
                             ORDER BY om.created_at""", oid)
        wss = t.fetch("SELECT id, name, slug, kind, created_at FROM workspaces WHERE organisation_id = $1 AND deleted_at IS NULL", oid)
        plan = org_plan(t, oid)
        usage = usage_summary(t, oid)
    return {"organisation": o, "members": members, "workspaces": wss, "plan": plan, "usage": usage}


@api("PATCH", "/api/v1/organisations/{org_id}/members/{user_id}", body=RoleBody)
def org_member_role(ctx: Ctx):
    oid, uid = ctx.uuid_param("org_id"), ctx.uuid_param("user_id")
    with ctx.tx() as t:
        o = require_org_admin(t, ctx.user_id, oid)
        target = t.fetchone("SELECT role_id FROM organisation_members WHERE organisation_id = $1 AND user_id = $2", oid, uid)
        if not target:
            raise not_found("Member")
        if (target["role_id"] == "owner" or ctx.body.role == "owner") and o["my_role"] != "owner":
            raise forbidden("Only an owner can grant or change the owner role")
        if target["role_id"] == "owner" and ctx.body.role != "owner":
            owners = t.fetchval("SELECT count(*) FROM organisation_members WHERE organisation_id = $1 AND role_id='owner' AND status='active'", oid)
            if owners <= 1:
                raise ApiError(409, "last_owner", "An organisation must keep at least one owner")
        t.execute("UPDATE organisation_members SET role_id = $3 WHERE organisation_id = $1 AND user_id = $2", oid, uid, ctx.body.role)
        audit(t, ctx, "org.member_role_changed", target_type="user", target_id=uid, organisation_id=oid,
              details={"from": target["role_id"], "to": ctx.body.role})
    return {"ok": True}


@api("POST", "/api/v1/organisations/{org_id}/members/{user_id}/deactivate")
def org_member_deactivate(ctx: Ctx):
    oid, uid = ctx.uuid_param("org_id"), ctx.uuid_param("user_id")
    with ctx.tx() as t:
        require_org_admin(t, ctx.user_id, oid)
        if uid == ctx.user_id:
            raise ApiError(409, "self_deactivate", "You cannot deactivate yourself")
        t.execute("UPDATE organisation_members SET status = 'deactivated' WHERE organisation_id = $1 AND user_id = $2", oid, uid)
        t.execute("""DELETE FROM workspace_members WHERE user_id = $2 AND workspace_id IN
                     (SELECT id FROM workspaces WHERE organisation_id = $1)""", oid, uid)
        audit(t, ctx, "org.member_deactivated", target_type="user", target_id=uid, organisation_id=oid)
    return {"ok": True}


# ----------------------------------------------------------- workspaces
@api("GET", "/api/v1/workspaces")
def list_workspaces(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        rows = t.fetch("""SELECT w.*, o.name AS organisation_name, o.kind AS organisation_kind,
                                 (SELECT count(*) FROM workspace_members m WHERE m.workspace_id = w.id) AS member_count,
                                 (SELECT count(*) FROM projects p WHERE p.workspace_id = w.id AND p.deleted_at IS NULL) AS project_count
                          FROM workspaces w JOIN organisations o ON o.id = w.organisation_id
                          WHERE w.deleted_at IS NULL ORDER BY w.kind = 'personal' DESC, w.name""")
        for r in rows:
            r["my_role"] = workspace_role(t, ctx.user_id, r["id"])
    return {"workspaces": rows}


@api("POST", "/api/v1/workspaces", body=WorkspaceBody)
def create_workspace(ctx: Ctx):
    b: WorkspaceBody = ctx.body
    with ctx.tx() as t:
        org = t.fetchone("""SELECT o.id, o.kind, om.role_id FROM organisations o JOIN organisation_members om ON om.organisation_id = o.id
                            WHERE o.id = $1::uuid AND om.user_id = $2 AND om.status='active'""", b.organisation_id, ctx.user_id)
        if not org:
            raise not_found("Organisation")
        if org["role_id"] not in ("owner", "admin"):
            raise forbidden("Only organisation owners and administrators can create workspaces")
        if org["kind"] == "personal":
            plan = org_plan(t, org["id"])
            if not plan["entitlements"].get("team_workspaces"):
                existing = t.fetchval("SELECT count(*) FROM workspaces WHERE organisation_id = $1 AND deleted_at IS NULL", org["id"])
                if existing >= 3:
                    raise ApiError(402, "plan_limit", "Personal organisations on this plan can have up to 3 workspaces. "
                                                      "Create a team organisation for shared workspaces.")
        wid = t.fetchval("""INSERT INTO workspaces (organisation_id, name, slug, kind, description, created_by)
                            VALUES ($1,$2,$3,$4,$5,$6) RETURNING id""", org["id"], b.name,
                         f"{slugify(b.name)}-{secrets.token_hex(2)}", b.kind if org["kind"] != "personal" else "team",
                         b.description, ctx.user_id)
        t.execute("INSERT INTO workspace_members (workspace_id, user_id, role_id, added_by) VALUES ($1,$2,'owner',$2)", wid, ctx.user_id)
        audit(t, ctx, "workspace.created", target_type="workspace", target_id=wid, workspace_id=wid, organisation_id=org["id"])
        ws = t.fetchone("SELECT * FROM workspaces WHERE id = $1", wid)
    return {"workspace": ws}


@api("GET", "/api/v1/workspaces/{ws_id}")
def get_workspace(ctx: Ctx):
    wid = ctx.uuid_param("ws_id")
    with ctx.tx(readonly=True) as t:
        ws = require_workspace(t, ctx.user_id, wid)
        members = t.fetch("""SELECT u.id, u.email, u.display_name, wm.role_id, wm.created_at FROM workspace_members wm
                             JOIN users u ON u.id = wm.user_id WHERE wm.workspace_id = $1 ORDER BY wm.created_at""", wid)
        invites = t.fetch("""SELECT id, email, role_id, status, expires_at, created_at FROM invitations
                             WHERE workspace_id = $1 AND status = 'pending' ORDER BY created_at DESC""", wid) \
            if ws["my_role"] in ("owner", "admin") else []
        org = t.fetchone("SELECT id, name, kind FROM organisations WHERE id = $1", ws["organisation_id"])
        usage = usage_summary(t, ws["organisation_id"])
        plan = org_plan(t, ws["organisation_id"])
    return {"workspace": ws, "members": members, "invitations": invites, "organisation": org, "usage": usage,
            "plan": {"id": plan["plan_id"], "name": plan["plan_name"], "entitlements": plan["entitlements"]}}


@api("PATCH", "/api/v1/workspaces/{ws_id}", body=WorkspacePatch)
def update_workspace(ctx: Ctx):
    wid = ctx.uuid_param("ws_id")
    from ..db import Json
    with ctx.tx() as t:
        require_workspace(t, ctx.user_id, wid, "workspace.manage")
        b = ctx.body
        if b.name is not None:
            t.execute("UPDATE workspaces SET name = $2 WHERE id = $1", wid, b.name)
        if b.description is not None:
            t.execute("UPDATE workspaces SET description = $2 WHERE id = $1", wid, b.description)
        if b.settings is not None:
            t.execute("UPDATE workspaces SET settings = settings || $2::jsonb WHERE id = $1", wid, Json(b.settings))
        audit(t, ctx, "workspace.updated", target_type="workspace", target_id=wid, workspace_id=wid,
              details=b.model_dump(exclude_unset=True))
        return {"workspace": t.fetchone("SELECT * FROM workspaces WHERE id = $1", wid)}


@api("DELETE", "/api/v1/workspaces/{ws_id}")
def delete_workspace(ctx: Ctx):
    wid = ctx.uuid_param("ws_id")
    with ctx.tx() as t:
        ws = require_workspace(t, ctx.user_id, wid, "workspace.manage")
        if ws["kind"] == "personal":
            raise ApiError(409, "personal_workspace", "The personal workspace cannot be deleted")
        if ws["my_role"] != "owner":
            raise forbidden("Only the workspace owner can delete it")
        t.execute("UPDATE workspaces SET deleted_at = now() WHERE id = $1", wid)
        t.execute("UPDATE projects SET deleted_at = now() WHERE workspace_id = $1 AND deleted_at IS NULL", wid)
        audit(t, ctx, "workspace.deleted", target_type="workspace", target_id=wid, workspace_id=wid)
    return {"ok": True}


@api("PATCH", "/api/v1/workspaces/{ws_id}/members/{user_id}", body=RoleBody)
def ws_member_role(ctx: Ctx):
    wid, uid = ctx.uuid_param("ws_id"), ctx.uuid_param("user_id")
    with ctx.tx() as t:
        ws = require_workspace(t, ctx.user_id, wid, "workspace.members")
        cur = t.fetchone("SELECT role_id FROM workspace_members WHERE workspace_id = $1 AND user_id = $2", wid, uid)
        if not cur:
            raise not_found("Member")
        if ROLE_RANK[ctx.body.role] > ROLE_RANK[ws["my_role"]] or (cur["role_id"] == "owner" and ws["my_role"] != "owner"):
            raise forbidden("You cannot grant a role above your own")
        if cur["role_id"] == "owner" and ctx.body.role != "owner":
            if t.fetchval("SELECT count(*) FROM workspace_members WHERE workspace_id = $1 AND role_id = 'owner'", wid) <= 1:
                raise ApiError(409, "last_owner", "A workspace must keep at least one owner")
        t.execute("UPDATE workspace_members SET role_id = $3 WHERE workspace_id = $1 AND user_id = $2", wid, uid, ctx.body.role)
        audit(t, ctx, "workspace.member_role_changed", target_type="user", target_id=uid, workspace_id=wid,
              details={"from": cur["role_id"], "to": ctx.body.role})
    return {"ok": True}


@api("DELETE", "/api/v1/workspaces/{ws_id}/members/{user_id}")
def ws_member_remove(ctx: Ctx):
    wid, uid = ctx.uuid_param("ws_id"), ctx.uuid_param("user_id")
    with ctx.tx() as t:
        if uid != ctx.user_id:
            require_workspace(t, ctx.user_id, wid, "workspace.members")
        cur = t.fetchone("SELECT role_id FROM workspace_members WHERE workspace_id = $1 AND user_id = $2", wid, uid)
        if not cur:
            raise not_found("Member")
        if cur["role_id"] == "owner" and t.fetchval(
                "SELECT count(*) FROM workspace_members WHERE workspace_id = $1 AND role_id = 'owner'", wid) <= 1:
            raise ApiError(409, "last_owner", "Transfer ownership before removing the last owner")
        t.execute("DELETE FROM workspace_members WHERE workspace_id = $1 AND user_id = $2", wid, uid)
        audit(t, ctx, "workspace.member_removed", target_type="user", target_id=uid, workspace_id=wid)
    return {"ok": True}


@api("POST", "/api/v1/workspaces/{ws_id}/invitations", body=InviteBody, rate="auth")
def invite(ctx: Ctx):
    wid = ctx.uuid_param("ws_id")
    b: InviteBody = ctx.body
    with ctx.tx() as t:
        ws = require_workspace(t, ctx.user_id, wid, "workspace.members")
        if ws["kind"] == "personal":
            raise ApiError(409, "personal_workspace", "Create a team workspace to invite members")
        if ROLE_RANK[b.role] > ROLE_RANK[ws["my_role"]]:
            raise forbidden("You cannot invite someone with a role above your own")
        if t.fetchval("""SELECT 1 FROM workspace_members wm JOIN users u ON u.id = wm.user_id
                         WHERE wm.workspace_id = $1 AND lower(u.email) = lower($2)""", wid, b.email):
            raise ApiError(409, "already_member", "This person is already a member")
        from ..services.billing import org_plan as _plan
        plan = _plan(t, ws["organisation_id"])
        seats = plan["entitlements"].get("seats")
        used = t.fetchval("SELECT count(*) FROM organisation_members WHERE organisation_id = $1 AND status='active'", ws["organisation_id"])
        pending = t.fetchval("SELECT count(*) FROM invitations WHERE organisation_id = $1 AND status='pending'", ws["organisation_id"])
        if seats is not None and used + pending >= max(seats, plan.get("seats") or 1):
            raise ApiError(402, "seat_limit", f"All {seats} seats on the {plan['plan_name']} plan are in use")
        token = new_token()
        iid = t.fetchval("""INSERT INTO invitations (organisation_id, workspace_id, email, role_id, token_hash, invited_by, expires_at)
                            VALUES ($1,$2,$3,$4,$5,$6, now() + interval '7 days') RETURNING id""",
                         ws["organisation_id"], wid, b.email, b.role, token_hash(token), ctx.user_id)
        audit(t, ctx, "workspace.invitation_sent", target_type="invitation", target_id=iid, workspace_id=wid,
              details={"email": b.email, "role": b.role})
    mail.send(ctx.settings, b.email, f"You're invited to {ws['name']} on Q-Studio",
              f"{ctx.user['display_name']} invited you to join the workspace '{ws['name']}' as {b.role}. "
              "The invitation expires in 7 days.", "Accept invitation",
              f"{ctx.settings.public_url}/invite?token={token}", kind="invitation")
    return {"id": iid, "status": "pending"}


@api("DELETE", "/api/v1/workspaces/{ws_id}/invitations/{inv_id}")
def revoke_invite(ctx: Ctx):
    wid, iid = ctx.uuid_param("ws_id"), ctx.uuid_param("inv_id")
    with ctx.tx() as t:
        require_workspace(t, ctx.user_id, wid, "workspace.members")
        n = t.execute("UPDATE invitations SET status = 'revoked', responded_at = now() WHERE id = $1 AND workspace_id = $2 AND status='pending'", iid, wid)
        if not n:
            raise not_found("Invitation")
        audit(t, ctx, "workspace.invitation_revoked", target_type="invitation", target_id=iid, workspace_id=wid)
    return {"ok": True}


class AcceptBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)


@api("POST", "/api/v1/invitations/accept", body=AcceptBody, rate="auth")
def accept_invite(ctx: Ctx):
    from ..db import DatabaseError
    with ctx.tx() as t:
        try:
            target = t.fetchval("SELECT app_accept_invitation($1)", token_hash(ctx.body.token))
        except DatabaseError as e:
            msg = {"P0002": "Invitation not found or already used", "P0003": "Invitation has expired",
                   "42501": "This invitation was sent to a different email address"}.get(e.sqlstate or "", "Invitation could not be accepted")
            raise ApiError(400, "invitation_invalid", msg)
        ws = t.fetchone("SELECT id, name, created_by FROM workspaces WHERE id = $1", target)
        audit(t, ctx, "workspace.invitation_accepted", target_type="workspace", target_id=target, workspace_id=ws["id"] if ws else None)
        if ws:
            notify(t, ws["created_by"], "member_joined", f"{ctx.user['display_name']} joined {ws['name']}",
                   workspace_id=ws["id"], link=f"/app/workspaces/{ws['id']}")
    return {"workspace_id": target}
