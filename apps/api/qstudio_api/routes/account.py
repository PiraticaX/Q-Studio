"""Profile, preferences, password change, API keys, consents, notifications and personal audit."""
from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field

from ..db import Json
from ..http import ApiError, Ctx, api
from ..security import PasswordPolicyError, check_password_policy, hash_password, new_api_key, verify_password
from ..services.events import audit
from .auth import public_user


class ProfileBody(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    organisation_name: str | None = Field(default=None, max_length=160)
    category: Literal["individual", "student", "educator", "researcher", "enterprise", "government"] | None = None
    country: str | None = Field(default=None, max_length=80)
    orcid: str | None = Field(default=None, pattern=r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$|^$")
    research_interests: str | None = Field(default=None, max_length=1000)
    timezone: str | None = Field(default=None, max_length=64)


class PrefsBody(BaseModel):
    theme: Literal["dark", "light", "system"] | None = None
    default_framework: Literal["qiskit", "pennylane", "cirq", "openqasm"] | None = None
    default_shots: int | None = Field(default=None, ge=1, le=1_000_000)
    editor_font_size: int | None = Field(default=None, ge=10, le=24)
    reduced_motion: bool | None = None


class PasswordBody(BaseModel):
    current_password: str
    new_password: str


class ApiKeyBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scopes: list[Literal["read", "write", "jobs", "*"]] = ["read"]
    expires_in_days: int | None = Field(default=90, ge=1, le=365)


class ConsentBody(BaseModel):
    kind: Literal["marketing", "ai_data"]
    granted: bool


@api("GET", "/api/v1/me", allow_unverified=True)
def me(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        prof = t.fetchone("SELECT * FROM user_profiles WHERE user_id = $1", ctx.user_id)
        prefs = t.fetchone("SELECT * FROM user_preferences WHERE user_id = $1", ctx.user_id)
        consents = t.fetch("""SELECT DISTINCT ON (kind) kind, granted, version, created_at FROM consents
                              WHERE user_id = $1 ORDER BY kind, created_at DESC""", ctx.user_id)
    return {"user": public_user(ctx.user), "profile": prof, "preferences": prefs, "consents": consents}


@api("PATCH", "/api/v1/me", body=ProfileBody, allow_unverified=True)
def update_profile(ctx: Ctx):
    b: ProfileBody = ctx.body
    with ctx.tx() as t:
        if b.display_name:
            t.execute("UPDATE users SET display_name = $2 WHERE id = $1", ctx.user_id, b.display_name.strip())
        fields = {k: v for k, v in b.model_dump(exclude_unset=True).items() if k != "display_name"}
        for k, v in fields.items():
            t.execute(f"UPDATE user_profiles SET {k} = $2 WHERE user_id = $1", ctx.user_id, v or None)  # k is from a fixed model
        audit(t, ctx, "account.profile_updated", target_type="user", target_id=ctx.user_id, details={"fields": sorted(b.model_dump(exclude_unset=True))})
    return me(ctx)


@api("PUT", "/api/v1/me/preferences", body=PrefsBody, allow_unverified=True)
def update_prefs(ctx: Ctx):
    vals = ctx.body.model_dump(exclude_unset=True, exclude_none=True)
    with ctx.tx() as t:
        for k, v in vals.items():
            t.execute(f"UPDATE user_preferences SET {k} = $2 WHERE user_id = $1", ctx.user_id, v)
        prefs = t.fetchone("SELECT * FROM user_preferences WHERE user_id = $1", ctx.user_id)
    return {"preferences": prefs}


@api("POST", "/api/v1/me/password", body=PasswordBody, rate="auth")
def change_password(ctx: Ctx):
    b: PasswordBody = ctx.body
    with ctx.tx() as t:
        row = t.fetchone("SELECT password_hash FROM users WHERE id = $1", ctx.user_id)
        if not verify_password(b.current_password, row["password_hash"]):
            raise ApiError(400, "invalid_credentials", "Current password is incorrect")
        try:
            check_password_policy(b.new_password, ctx.user["email"])
        except PasswordPolicyError as e:
            raise ApiError(422, "weak_password", str(e))
        t.execute("UPDATE users SET password_hash = $2 WHERE id = $1", ctx.user_id, hash_password(b.new_password))
        t.execute("UPDATE sessions SET revoked_at = now() WHERE user_id = $1 AND id <> $2 AND revoked_at IS NULL",
                  ctx.user_id, ctx.session["id"] if ctx.session else None)
        audit(t, ctx, "account.password_changed", target_type="user", target_id=ctx.user_id)
    return {"ok": True, "other_sessions_revoked": True}


@api("GET", "/api/v1/me/api-keys")
def list_keys(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        return {"api_keys": t.fetch("""SELECT id, name, prefix, scopes, created_at, expires_at, last_used_at, revoked_at
                                       FROM api_keys WHERE user_id = $1 ORDER BY created_at DESC""", ctx.user_id)}


@api("POST", "/api/v1/me/api-keys", body=ApiKeyBody)
def create_key(ctx: Ctx):
    if ctx.auth_method == "api_key":
        raise ApiError(403, "forbidden", "API keys cannot create API keys")
    raw, prefix, h = new_api_key()
    exp = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=ctx.body.expires_in_days) if ctx.body.expires_in_days else None
    with ctx.tx() as t:
        kid = t.fetchval("""INSERT INTO api_keys (user_id, name, prefix, key_hash, scopes, expires_at)
                            VALUES ($1,$2,$3,$4,$5,$6) RETURNING id""", ctx.user_id, ctx.body.name, prefix, h,
                         list(ctx.body.scopes), exp)
        audit(t, ctx, "account.api_key_created", target_type="api_key", target_id=kid, details={"scopes": ctx.body.scopes})
    return {"id": kid, "key": raw, "prefix": prefix, "expires_at": exp,
            "warning": "Copy this key now. It is shown only once and stored only as a hash."}


@api("DELETE", "/api/v1/me/api-keys/{key_id}")
def revoke_key(ctx: Ctx):
    kid = ctx.uuid_param("key_id")
    with ctx.tx() as t:
        n = t.execute("UPDATE api_keys SET revoked_at = now() WHERE id = $1 AND user_id = $2 AND revoked_at IS NULL", kid, ctx.user_id)
        if not n:
            raise ApiError(404, "not_found", "API key not found")
        audit(t, ctx, "account.api_key_revoked", target_type="api_key", target_id=kid)
    return {"ok": True}


@api("POST", "/api/v1/me/consents", body=ConsentBody)
def set_consent(ctx: Ctx):
    with ctx.tx() as t:
        t.execute("INSERT INTO consents (user_id, kind, version, granted, source) VALUES ($1,$2,'2026-12',$3,'settings')",
                  ctx.user_id, ctx.body.kind, ctx.body.granted)
        audit(t, ctx, "account.consent", target_type="user", target_id=ctx.user_id,
              details={"kind": ctx.body.kind, "granted": ctx.body.granted})
    return {"ok": True}


@api("GET", "/api/v1/me/export")
def export_my_data(ctx: Ctx):
    """Personal data export (privacy right of access). Project content is exported per project."""
    with ctx.tx() as t:
        data = {
            "user": public_user(ctx.user),
            "profile": t.fetchone("SELECT * FROM user_profiles WHERE user_id = $1", ctx.user_id),
            "preferences": t.fetchone("SELECT * FROM user_preferences WHERE user_id = $1", ctx.user_id),
            "consents": t.fetch("SELECT kind, version, granted, source, created_at FROM consents WHERE user_id = $1", ctx.user_id),
            "sessions": t.fetch("SELECT created_at, last_seen_at, user_agent, ip FROM sessions WHERE user_id = $1", ctx.user_id),
            "memberships": t.fetch("""SELECT w.name AS workspace, wm.role_id, wm.created_at FROM workspace_members wm
                                      JOIN workspaces w ON w.id = wm.workspace_id WHERE wm.user_id = $1""", ctx.user_id),
            "audit": t.fetch("SELECT ts, action, outcome, ip FROM audit_logs WHERE actor_user_id = $1 ORDER BY ts DESC LIMIT 1000", ctx.user_id),
        }
        audit(t, ctx, "account.data_export", target_type="user", target_id=ctx.user_id)
    return data


# --------------------------------------------------------------- notifications
@api("GET", "/api/v1/notifications")
def list_notifications(ctx: Ctx):
    unread_only = ctx.query.get("unread") == "1"
    with ctx.tx(readonly=True) as t:
        rows = t.fetch(f"""SELECT * FROM notifications WHERE user_id = $1 AND archived_at IS NULL
                           {"AND read_at IS NULL" if unread_only else ""} ORDER BY created_at DESC LIMIT $2""",
                       ctx.user_id, ctx.q_int("limit", 50))
        unread = t.fetchval("SELECT count(*) FROM notifications WHERE user_id = $1 AND read_at IS NULL AND archived_at IS NULL", ctx.user_id)
    return {"notifications": rows, "unread": unread}


class NotifBody(BaseModel):
    ids: list[str] | None = None
    action: Literal["read", "archive"] = "read"


@api("POST", "/api/v1/notifications/mark", body=NotifBody)
def mark_notifications(ctx: Ctx):
    col = "read_at" if ctx.body.action == "read" else "archived_at"
    with ctx.tx() as t:
        if ctx.body.ids:
            n = t.execute(f"UPDATE notifications SET {col} = coalesce({col}, now()) WHERE user_id = $1 AND id = ANY($2::uuid[])",
                          ctx.user_id, ctx.body.ids)
        else:
            n = t.execute(f"UPDATE notifications SET {col} = coalesce({col}, now()) WHERE user_id = $1", ctx.user_id)
    return {"updated": n}


@api("GET", "/api/v1/audit")
def my_audit(ctx: Ctx):
    ws = ctx.query.get("workspace_id")
    with ctx.tx(readonly=True) as t:
        if ws:
            rows = t.fetch("""SELECT a.*, u.display_name AS actor_name FROM audit_logs a LEFT JOIN users u ON u.id = a.actor_user_id
                              WHERE a.workspace_id = $1::uuid ORDER BY a.ts DESC LIMIT $2""", ws, ctx.q_int("limit", 100, hi=500))
        else:
            rows = t.fetch("""SELECT a.*, u.display_name AS actor_name FROM audit_logs a LEFT JOIN users u ON u.id = a.actor_user_id
                              ORDER BY a.ts DESC LIMIT $1""", ctx.q_int("limit", 100, hi=500))
    return {"events": rows}


_ = Json


class ContactBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=320)
    organisation: str = Field(default="", max_length=200)
    message: str = Field(min_length=1, max_length=5000)


@api("POST", "/api/v1/contact", auth="none", body=ContactBody, rate="auth", csrf=False)
def contact(ctx: Ctx):
    import os
    from .auth import _email
    from ..services import email as mail
    try:
        sender = _email(ctx.body.email)
    except ValueError:
        raise ApiError(422, "invalid_email", "Enter a valid email address")
    to = os.environ.get("QSTUDIO_CONTACT_EMAIL", "")
    if not to and ctx.settings.is_production:
        raise ApiError(503, "contact_not_configured", "The contact form is not configured; email the QIRIS team directly.")
    mail.send(ctx.settings, to or "contact@localhost", f"Q-Studio contact: {ctx.body.name}",
              f"From {ctx.body.name} <{sender}> ({ctx.body.organisation or 'no organisation'}):\n\n{ctx.body.message}", kind="contact")
    return {"ok": True}
