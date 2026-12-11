"""Registration, login/logout, email verification, password reset, sessions, MFA and OAuth."""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import re
import secrets
import uuid
from typing import Literal
from urllib.parse import urlencode

from pydantic import BaseModel, Field, field_validator
from starlette.responses import RedirectResponse

from ..db import Json, Tx
from ..http import CSRF_COOKIE, SESSION_COOKIE, ApiError, Ctx, api
from ..security import (PasswordPolicyError, SecretBox, check_password_policy, hash_password, new_token, token_hash,
                        totp_new_secret, totp_uri, totp_verify, verify_password)
from ..services import email as mail
from ..services.events import audit

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
TERMS_VERSION = "2026-11"
LOCK_THRESHOLD = 5
LOCK_MINUTES = 15


def _email(v: str) -> str:
    v = v.strip()
    if not EMAIL_RE.match(v) or len(v) > 320:
        raise ValueError("Enter a valid email address")
    return v


class RegisterBody(BaseModel):
    email: str
    password: str
    display_name: str = Field(min_length=1, max_length=120)
    country: str | None = Field(default=None, max_length=80)
    organisation: str | None = Field(default=None, max_length=160)
    category: Literal["individual", "student", "educator", "researcher", "enterprise", "government"] = "individual"
    accept_terms: bool
    marketing_opt_in: bool = False
    _v = field_validator("email")(_email)


class LoginBody(BaseModel):
    email: str
    password: str
    totp: str | None = None


class TokenBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class EmailBody(BaseModel):
    email: str
    _v = field_validator("email")(_email)


class OtpRequestBody(BaseModel):
    email: str
    _v = field_validator("email")(_email)


class OtpVerifyBody(BaseModel):
    email: str
    code: str = Field(min_length=6, max_length=6, pattern=r"^[0-9]{6}$")
    _v = field_validator("email")(_email)


class ResetBody(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str


class CodeBody(BaseModel):
    code: str = Field(min_length=6, max_length=8)


class DisableMfaBody(BaseModel):
    password: str
    code: str


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:48] or "workspace"


def public_user(u: dict) -> dict:
    return {k: u.get(k) for k in ("id", "email", "display_name", "status", "email_verified_at", "mfa_enabled",
                                  "is_platform_admin", "created_at", "last_login_at")}


def create_personal_tenant(t: Tx, user_id: uuid.UUID, display_name: str) -> uuid.UUID:
    """Personal organisation + workspace + free subscription for a new user (runs as that user under RLS)."""
    slug = f"{slugify(display_name)}-{secrets.token_hex(3)}"
    org_id = t.fetchval("""INSERT INTO organisations (name, slug, kind, created_by) VALUES ($1,$2,'personal',$3) RETURNING id""",
                        f"{display_name} (personal)", slug, user_id)
    t.execute("INSERT INTO organisation_members (organisation_id, user_id, role_id) VALUES ($1,$2,'owner')", org_id, user_id)
    ws_id = t.fetchval("""INSERT INTO workspaces (organisation_id, name, slug, kind, created_by)
                          VALUES ($1,'Personal','personal','personal',$2) RETURNING id""", org_id, user_id)
    t.execute("INSERT INTO workspace_members (workspace_id, user_id, role_id, added_by) VALUES ($1,$2,'owner',$2)", ws_id, user_id)
    t.execute("""INSERT INTO subscriptions (organisation_id, plan_id, status, seats, payment_provider)
                 VALUES ($1,'free','active',1,'none')""", org_id)
    return ws_id


def start_session(ctx: Ctx, t: Tx, user_id: uuid.UUID) -> str:
    token = new_token()
    csrf = new_token(24)
    expires = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=ctx.settings.session_days)
    t.execute("""INSERT INTO sessions (user_id, token_hash, csrf_token, user_agent, ip, expires_at)
                 VALUES ($1,$2,$3,$4,$5,$6)""", user_id, token_hash(token), csrf, ctx.user_agent, ctx.ip, expires)
    secure = ctx.settings.cookie_secure
    ctx.set_cookie(SESSION_COOKIE, token, httponly=True, secure=secure, samesite="lax", path="/",
                   max_age=ctx.settings.session_days * 86400)
    ctx.set_cookie(CSRF_COOKIE, csrf, httponly=False, secure=secure, samesite="lax", path="/",
                   max_age=ctx.settings.session_days * 86400)
    return csrf


def _deliver(ctx: Ctx, *args, **kwargs) -> None:
    """Convert provider failures into a safe, actionable API error."""
    try:
        mail.send(ctx.settings, *args, **kwargs)
    except mail.EmailDeliveryError:
        raise ApiError(503, "email_delivery_unavailable",
                       "We could not send the email right now. Please try again in a few minutes.")


def _send_verification(ctx: Ctx, t: Tx, user: dict) -> None:
    token = new_token()
    t.execute("UPDATE auth_tokens SET used_at = now() WHERE user_id = $1 AND kind = 'verify_email' AND used_at IS NULL", user["id"])
    t.execute("""INSERT INTO auth_tokens (user_id, kind, token_hash, expires_at)
                 VALUES ($1,'verify_email',$2, now() + interval '48 hours')""", user["id"], token_hash(token))
    _deliver(ctx, user["email"], "Verify your Q-Studio email address",
              f"Hello {user['display_name']}, confirm your email address to activate your Q-Studio account. "
              "This link expires in 48 hours and can be used once.",
              "Verify email", f"{ctx.settings.public_url}/verify-email?token={token}", kind="verify_email")


def _workspaces(t: Tx, user_id: uuid.UUID) -> list[dict]:
    return t.fetch("""SELECT w.id, w.name, w.slug, w.kind, w.organisation_id, o.name AS organisation_name, wm.role_id AS role
                      FROM workspace_members wm JOIN workspaces w ON w.id = wm.workspace_id
                      JOIN organisations o ON o.id = w.organisation_id
                      WHERE wm.user_id = $1 AND w.deleted_at IS NULL ORDER BY w.kind = 'personal' DESC, w.name""", user_id)


@api("POST", "/api/v1/auth/register", auth="none", body=RegisterBody, rate="auth")
def register(ctx: Ctx):
    b: RegisterBody = ctx.body
    if not b.accept_terms:
        raise ApiError(422, "terms_required", "You must accept the terms of service and privacy policy")
    try:
        check_password_policy(b.password, b.email)
    except PasswordPolicyError as e:
        raise ApiError(422, "weak_password", str(e))
    user_id = uuid.uuid4()
    status = "unverified" if ctx.settings.email_verification_required else "active"
    pw = hash_password(b.password)
    with ctx.db.tx(user_id) as t:
        if t.fetchval("SELECT 1 FROM users WHERE lower(email) = lower($1)", b.email):
            raise ApiError(409, "email_taken", "An account with this email already exists. Sign in or reset your password.")
        t.execute("""INSERT INTO users (id, email, password_hash, display_name, status, email_verified_at)
                     VALUES ($1,$2,$3,$4,$5, CASE WHEN $5 = 'active' THEN now() END)""",
                  user_id, b.email, pw, b.display_name.strip(), status)
        t.execute("""INSERT INTO user_profiles (user_id, organisation_name, category, country) VALUES ($1,$2,$3,$4)""",
                  user_id, b.organisation, b.category, b.country)
        t.execute("INSERT INTO user_preferences (user_id) VALUES ($1)", user_id)
        for kind, granted in (("terms", True), ("privacy", True), ("marketing", b.marketing_opt_in)):
            t.execute("INSERT INTO consents (user_id, kind, version, granted, source) VALUES ($1,$2,$3,$4,'registration')",
                      user_id, kind, TERMS_VERSION, granted)
        create_personal_tenant(t, user_id, b.display_name.strip())
        user = t.fetchone("SELECT * FROM users WHERE id = $1", user_id)
        if status == "unverified":
            _send_verification(ctx, t, user)
        csrf = start_session(ctx, t, user_id)
        audit(t, ctx, "auth.register", target_type="user", target_id=user_id, actor_id=user_id)
    return {"user": public_user(user), "csrf_token": csrf, "verification_required": status == "unverified"}


@api("POST", "/api/v1/auth/login", auth="none", body=LoginBody, rate="auth")
def login(ctx: Ctx):
    b: LoginBody = ctx.body
    generic = ApiError(401, "invalid_credentials", "Invalid email or password")
    failure: ApiError | None = None
    csrf = None
    with ctx.db.tx() as t:  # failures are committed (lockout counters, audit) before the error is raised
        u = t.fetchone("SELECT * FROM users WHERE lower(email) = lower($1)", b.email.strip())
        if u is None:
            verify_password(b.password, None)
            failure = generic
        elif u["locked_until"] and u["locked_until"] > dt.datetime.now(dt.timezone.utc):
            failure = ApiError(423, "account_locked", "Too many failed attempts. Try again later or reset your password.")
        elif not verify_password(b.password, u["password_hash"]):
            n = u["failed_logins"] + 1
            lock = n >= LOCK_THRESHOLD
            t.execute("UPDATE users SET failed_logins = $2, locked_until = $3 WHERE id = $1", u["id"], 0 if lock else n,
                      dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=LOCK_MINUTES) if lock else None)
            audit(t, ctx, "auth.login", target_type="user", target_id=u["id"], outcome="failure", actor_id=u["id"],
                  details={"reason": "bad_password", "locked": lock})
            failure = generic
        elif u["status"] in ("suspended", "deactivated", "deleted", "deletion_pending"):
            failure = ApiError(403, "account_inactive", f"This account is {u['status']}. Contact support.")
        elif u["status"] == "unverified":
            failure = ApiError(403, "email_unverified", "Verify your email address before signing in")
        elif u["mfa_enabled"] and not b.totp:
            failure = ApiError(401, "mfa_required", "Enter the 6-digit code from your authenticator app")
        elif u["mfa_enabled"] and not totp_verify(SecretBox(ctx.settings.secret_key).decrypt(
                bytes(u["mfa_secret_ciphertext"]), str(u["id"]).encode()).decode(), b.totp or ""):
            audit(t, ctx, "auth.login", target_type="user", target_id=u["id"], outcome="failure", actor_id=u["id"],
                  details={"reason": "bad_totp"})
            failure = ApiError(401, "mfa_invalid", "The authentication code is incorrect")
        else:
            t.execute("UPDATE users SET failed_logins = 0, locked_until = NULL, last_login_at = now() WHERE id = $1", u["id"])
            csrf = start_session(ctx, t, u["id"])
            audit(t, ctx, "auth.login", target_type="user", target_id=u["id"], actor_id=u["id"])
    if failure is not None:
        ctx.response_cookies.clear()
        raise failure
    return {"user": public_user(u), "csrf_token": csrf}


@api("POST", "/api/v1/auth/request-otp", auth="none", body=OtpRequestBody, rate="auth")
def request_otp(ctx: Ctx):
    """Send a short-lived passwordless login OTP without revealing account existence."""
    with ctx.db.tx() as t:
        u = t.fetchone("SELECT * FROM users WHERE lower(email) = lower($1) AND status NOT IN ('deleted','deactivated')",
                       ctx.body.email)
        if u is not None:
            recent = t.fetchval("""SELECT count(*) FROM auth_tokens WHERE user_id = $1 AND kind = 'email_otp'
                                 AND created_at > now() - interval '1 hour'""", u["id"])
            if recent < 5:
                code = f"{secrets.randbelow(1_000_000):06d}"
                t.execute("UPDATE auth_tokens SET used_at = now() WHERE user_id = $1 AND kind = 'email_otp' AND used_at IS NULL",
                          u["id"])
                t.execute("""INSERT INTO auth_tokens (user_id, kind, token_hash, expires_at)
                             VALUES ($1,'email_otp',$2, now() + interval '10 minutes')""",
                          u["id"], token_hash(code))
                _deliver(ctx, u["email"], "Your Q-Studio sign-in code",
                          f"Your one-time Q-Studio sign-in code is {code}. It expires in 10 minutes and can be used once.",
                          kind="email_otp")
    return {"ok": True, "message": "If an account exists for that email, a sign-in code has been sent."}


@api("POST", "/api/v1/auth/verify-otp", auth="none", body=OtpVerifyBody, rate="auth")
def verify_otp(ctx: Ctx):
    _require_non_google_auth(ctx)
    with ctx.db.tx() as t:
        row = t.fetchone("""SELECT a.*, u.* FROM auth_tokens a JOIN users u ON u.id = a.user_id
                          WHERE lower(u.email) = lower($1) AND a.kind = 'email_otp' AND a.token_hash = $2
                          FOR UPDATE""", ctx.body.email, token_hash(ctx.body.code))
        now = dt.datetime.now(dt.timezone.utc)
        if row is None or row["used_at"] is not None or row["expires_at"] < now:
            raise ApiError(401, "invalid_otp", "The sign-in code is invalid or has expired")
        if row["status"] in ("suspended", "deactivated", "deleted", "deletion_pending"):
            raise ApiError(403, "account_inactive", f"This account is {row['status']}. Contact support.")
        t.execute("UPDATE auth_tokens SET used_at = now() WHERE id = $1", row["id"])
        t.execute("""UPDATE users SET status = CASE WHEN status = 'unverified' THEN 'active' ELSE status END,
                     email_verified_at = coalesce(email_verified_at, now()), last_login_at = now(),
                     failed_logins = 0, locked_until = NULL WHERE id = $1""", row["user_id"])
        csrf = start_session(ctx, t, row["user_id"])
        audit(t, ctx, "auth.login", target_type="user", target_id=row["user_id"], actor_id=row["user_id"],
              details={"method": "email_otp"})
    return {"user": public_user(row), "csrf_token": csrf}


@api("POST", "/api/v1/auth/logout", auth="user", allow_unverified=True)
def logout(ctx: Ctx):
    with ctx.tx() as t:
        if ctx.session:
            t.execute("UPDATE sessions SET revoked_at = now() WHERE id = $1", ctx.session["id"])
        audit(t, ctx, "auth.logout", target_type="user", target_id=ctx.user_id)
    ctx.set_cookie(SESSION_COOKIE, "")
    ctx.set_cookie(CSRF_COOKIE, "")
    return {"ok": True}


@api("POST", "/api/v1/auth/logout-all", auth="user", allow_unverified=True)
def logout_all(ctx: Ctx):
    with ctx.tx() as t:
        n = t.execute("UPDATE sessions SET revoked_at = now() WHERE user_id = $1 AND revoked_at IS NULL", ctx.user_id)
        audit(t, ctx, "auth.logout_all", target_type="user", target_id=ctx.user_id, details={"sessions": n})
    ctx.set_cookie(SESSION_COOKIE, "")
    ctx.set_cookie(CSRF_COOKIE, "")
    return {"revoked": n}


@api("GET", "/api/v1/auth/session", auth="optional")
def session_info(ctx: Ctx):
    s = ctx.settings
    features = {"google_oauth": s.google_enabled, "copilot": True, "copilot_mode": "local_knowledge",
                "email_verification": s.email_verification_required, "environment": s.env,
                "google_only_auth": s.google_only_auth,
                "dev_outbox": s.dev_tools_enabled and s.email_backend == "console"}
    if ctx.user is None:
        return {"user": None, "features": features}
    with ctx.tx(readonly=True) as t:
        prefs = t.fetchone("SELECT * FROM user_preferences WHERE user_id = $1", ctx.user_id)
        prof = t.fetchone("SELECT * FROM user_profiles WHERE user_id = $1", ctx.user_id)
        ws = _workspaces(t, ctx.user_id) if ctx.user["status"] == "active" else []
    return {"user": public_user(ctx.user), "csrf_token": ctx.session["csrf_token"] if ctx.session else None,
            "preferences": prefs, "profile": prof, "workspaces": ws, "features": features}


@api("POST", "/api/v1/auth/verify-email", auth="none", body=TokenBody, rate="auth")
def verify_email(ctx: Ctx):
    with ctx.db.tx() as t:
        row = t.fetchone("""SELECT * FROM auth_tokens WHERE token_hash = $1 AND kind = 'verify_email'
                            FOR UPDATE""", token_hash(ctx.body.token))
        if row is None or row["used_at"] is not None or row["expires_at"] < dt.datetime.now(dt.timezone.utc):
            raise ApiError(400, "invalid_token", "This verification link is invalid or has expired. Request a new one.")
        t.execute("UPDATE auth_tokens SET used_at = now() WHERE id = $1", row["id"])
        t.execute("""UPDATE users SET status = CASE WHEN status = 'unverified' THEN 'active' ELSE status END,
                     email_verified_at = coalesce(email_verified_at, now()) WHERE id = $1""", row["user_id"])
        audit(t, ctx, "auth.verify_email", target_type="user", target_id=row["user_id"], actor_id=row["user_id"])
    return {"ok": True}


@api("POST", "/api/v1/auth/resend-verification", auth="user", allow_unverified=True, rate="auth")
def resend_verification(ctx: Ctx):
    if ctx.user["status"] != "unverified":
        return {"ok": True, "already_verified": True}
    with ctx.tx() as t:
        recent = t.fetchval("""SELECT count(*) FROM auth_tokens WHERE user_id = $1 AND kind = 'verify_email'
                               AND created_at > now() - interval '1 hour'""", ctx.user_id)
        if recent >= 5:
            raise ApiError(429, "rate_limited", "Too many verification emails requested. Try again later.")
        _send_verification(ctx, t, ctx.user)
    return {"ok": True}


@api("POST", "/api/v1/auth/forgot-password", auth="none", body=EmailBody, rate="auth")
def forgot_password(ctx: Ctx):
    with ctx.db.tx() as t:
        u = t.fetchone("SELECT * FROM users WHERE lower(email) = lower($1) AND status NOT IN ('deleted')", ctx.body.email)
        if u is not None:
            recent = t.fetchval("""SELECT count(*) FROM auth_tokens WHERE user_id = $1 AND kind = 'reset_password'
                                   AND created_at > now() - interval '1 hour'""", u["id"])
            if recent < 5:
                token = new_token()
                t.execute("""INSERT INTO auth_tokens (user_id, kind, token_hash, expires_at)
                             VALUES ($1,'reset_password',$2, now() + interval '1 hour')""", u["id"], token_hash(token))
                _deliver(ctx, u["email"], "Reset your Q-Studio password",
                          "We received a request to reset your password. The link expires in one hour. "
                          "If you did not request this, you can ignore this email.",
                          "Reset password", f"{ctx.settings.public_url}/reset-password?token={token}", kind="reset_password")
                audit(t, ctx, "auth.password_reset_requested", target_type="user", target_id=u["id"], actor_id=u["id"])
    # Identical response whether or not the account exists (no enumeration).
    return {"ok": True, "message": "If an account exists for that email, a reset link has been sent."}


@api("POST", "/api/v1/auth/reset-password", auth="none", body=ResetBody, rate="auth")
def reset_password(ctx: Ctx):
    with ctx.db.tx() as t:
        row = t.fetchone("""SELECT a.*, u.email FROM auth_tokens a JOIN users u ON u.id = a.user_id
                            WHERE a.token_hash = $1 AND a.kind = 'reset_password' FOR UPDATE""", token_hash(ctx.body.token))
        if row is None or row["used_at"] is not None or row["expires_at"] < dt.datetime.now(dt.timezone.utc):
            raise ApiError(400, "invalid_token", "This reset link is invalid or has expired.")
        try:
            check_password_policy(ctx.body.password, row["email"])
        except PasswordPolicyError as e:
            raise ApiError(422, "weak_password", str(e))
        t.execute("UPDATE auth_tokens SET used_at = now() WHERE id = $1", row["id"])
        t.execute("""UPDATE users SET password_hash = $2, failed_logins = 0, locked_until = NULL,
                     status = CASE WHEN status = 'unverified' THEN 'active' ELSE status END,
                     email_verified_at = coalesce(email_verified_at, now()) WHERE id = $1""",
                  row["user_id"], hash_password(ctx.body.password))
        t.execute("UPDATE sessions SET revoked_at = now() WHERE user_id = $1 AND revoked_at IS NULL", row["user_id"])
        audit(t, ctx, "auth.password_reset", target_type="user", target_id=row["user_id"], actor_id=row["user_id"])
    return {"ok": True}


@api("GET", "/api/v1/auth/sessions", auth="user", allow_unverified=True)
def list_sessions(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        rows = t.fetch("""SELECT id, user_agent, ip, created_at, last_seen_at, expires_at FROM sessions
                          WHERE user_id = $1 AND revoked_at IS NULL AND expires_at > now() ORDER BY last_seen_at DESC""",
                       ctx.user_id)
    for r in rows:
        r["current"] = bool(ctx.session and r["id"] == ctx.session["id"])
    return {"sessions": rows}


@api("DELETE", "/api/v1/auth/sessions/{session_id}", auth="user", allow_unverified=True)
def revoke_session(ctx: Ctx):
    sid = ctx.uuid_param("session_id")
    with ctx.tx() as t:
        n = t.execute("UPDATE sessions SET revoked_at = now() WHERE id = $1 AND user_id = $2 AND revoked_at IS NULL",
                      sid, ctx.user_id)
        if n == 0:
            raise ApiError(404, "not_found", "Session not found")
        audit(t, ctx, "auth.session_revoked", target_type="session", target_id=sid)
    return {"ok": True}


# ------------------------------------------------------------------- MFA
@api("POST", "/api/v1/auth/mfa/setup", auth="user")
def mfa_setup(ctx: Ctx):
    if ctx.user["mfa_enabled"]:
        raise ApiError(409, "mfa_already_enabled", "Two-factor authentication is already enabled")
    secret = totp_new_secret()
    blob = SecretBox(ctx.settings.secret_key).encrypt(secret.encode(), str(ctx.user_id).encode())
    with ctx.tx() as t:
        t.execute("UPDATE users SET mfa_secret_ciphertext = $2 WHERE id = $1", ctx.user_id, blob)
    return {"secret": secret, "otpauth_uri": totp_uri(secret, ctx.user["email"])}


@api("POST", "/api/v1/auth/mfa/enable", auth="user", body=CodeBody)
def mfa_enable(ctx: Ctx):
    with ctx.tx() as t:
        u = t.fetchone("SELECT mfa_secret_ciphertext FROM users WHERE id = $1", ctx.user_id)
        if not u or not u["mfa_secret_ciphertext"]:
            raise ApiError(409, "mfa_not_setup", "Start two-factor setup first")
        secret = SecretBox(ctx.settings.secret_key).decrypt(bytes(u["mfa_secret_ciphertext"]), str(ctx.user_id).encode()).decode()
        if not totp_verify(secret, ctx.body.code):
            raise ApiError(400, "mfa_invalid", "The code is incorrect")
        t.execute("UPDATE users SET mfa_enabled = true WHERE id = $1", ctx.user_id)
        audit(t, ctx, "auth.mfa_enabled", target_type="user", target_id=ctx.user_id)
    return {"ok": True}


@api("POST", "/api/v1/auth/mfa/disable", auth="user", body=DisableMfaBody)
def mfa_disable(ctx: Ctx):
    with ctx.tx() as t:
        u = t.fetchone("SELECT password_hash, mfa_secret_ciphertext, mfa_enabled FROM users WHERE id = $1", ctx.user_id)
        if not u["mfa_enabled"]:
            return {"ok": True}
        secret = SecretBox(ctx.settings.secret_key).decrypt(bytes(u["mfa_secret_ciphertext"]), str(ctx.user_id).encode()).decode()
        if not verify_password(ctx.body.password, u["password_hash"]) or not totp_verify(secret, ctx.body.code):
            raise ApiError(400, "invalid_credentials", "Password or code is incorrect")
        t.execute("UPDATE users SET mfa_enabled = false, mfa_secret_ciphertext = NULL WHERE id = $1", ctx.user_id)
        audit(t, ctx, "auth.mfa_disabled", target_type="user", target_id=ctx.user_id)
    return {"ok": True}


# ----------------------------------------------------------- Google OAuth
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS = "https://www.googleapis.com/oauth2/v3/certs"


@api("GET", "/api/v1/auth/oauth/google/start", auth="none", rate="auth")
def google_start(ctx: Ctx):
    s = ctx.settings
    if not s.google_enabled:
        raise ApiError(404, "oauth_not_configured", "Google sign-in is not configured for this deployment")
    state, verifier = new_token(24), new_token(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    q = urlencode({"client_id": s.google_client_id, "redirect_uri": f"{s.public_url}/api/v1/auth/oauth/google/callback",
                   "response_type": "code", "scope": "openid email profile", "state": state,
                   "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"})
    resp = RedirectResponse(f"{GOOGLE_AUTH}?{q}", status_code=302)
    for k, v in (("qs_oauth_state", state), ("qs_oauth_verifier", verifier)):
        resp.set_cookie(k, v, httponly=True, secure=s.cookie_secure, samesite="lax", max_age=600, path="/api/v1/auth/oauth")
    return resp


@api("GET", "/api/v1/auth/oauth/google/callback", auth="none", rate="auth")
def google_callback(ctx: Ctx):
    import jwt
    import requests
    s = ctx.settings
    if not s.google_enabled:
        raise ApiError(404, "oauth_not_configured", "Google sign-in is not configured")
    if ctx.query.get("state") != ctx.request.cookies.get("qs_oauth_state") or not ctx.query.get("code"):
        raise ApiError(400, "oauth_state", "OAuth state mismatch; start sign-in again")
    r = requests.post(GOOGLE_TOKEN, timeout=20, data={
        "code": ctx.query["code"], "client_id": s.google_client_id, "client_secret": s.google_client_secret,
        "redirect_uri": f"{s.public_url}/api/v1/auth/oauth/google/callback", "grant_type": "authorization_code",
        "code_verifier": ctx.request.cookies.get("qs_oauth_verifier", "")})
    if r.status_code != 200:
        raise ApiError(400, "oauth_exchange", "Google rejected the authorisation code")
    id_token = r.json()["id_token"]
    jwks = jwt.PyJWKClient(GOOGLE_JWKS)
    claims = jwt.decode(id_token, jwks.get_signing_key_from_jwt(id_token).key, algorithms=["RS256"],
                        audience=s.google_client_id, issuer=["https://accounts.google.com", "accounts.google.com"])
    if not claims.get("email_verified"):
        raise ApiError(400, "oauth_email_unverified", "Your Google email address is not verified")
    with ctx.db.tx() as t:
        u = t.fetchone("SELECT * FROM users WHERE google_sub = $1 OR lower(email) = lower($2) ORDER BY google_sub NULLS LAST LIMIT 1",
                       claims["sub"], claims["email"])
    if u is None:
        uid = uuid.uuid4()
        with ctx.db.tx(uid) as t:
            name = claims.get("name") or claims["email"].split("@")[0]
            t.execute("""INSERT INTO users (id, email, display_name, status, email_verified_at, google_sub)
                         VALUES ($1,$2,$3,'active',now(),$4)""", uid, claims["email"], name, claims["sub"])
            t.execute("INSERT INTO user_profiles (user_id) VALUES ($1)", uid)
            t.execute("INSERT INTO user_preferences (user_id) VALUES ($1)", uid)
            create_personal_tenant(t, uid, name)
            audit(t, ctx, "auth.register", target_type="user", target_id=uid, actor_id=uid, details={"method": "google"})
        user_id = uid
    else:
        user_id = u["id"]
        with ctx.db.tx(user_id) as t:
            t.execute("""UPDATE users SET google_sub = coalesce(google_sub, $2), last_login_at = now(),
                         status = CASE WHEN status='unverified' THEN 'active' ELSE status END,
                         email_verified_at = coalesce(email_verified_at, now()) WHERE id = $1""", user_id, claims["sub"])
    with ctx.db.tx(user_id) as t:
        start_session(ctx, t, user_id)
        audit(t, ctx, "auth.login", target_type="user", target_id=user_id, actor_id=user_id, details={"method": "google"})
    resp = RedirectResponse(f"{s.public_url}/app", status_code=302)
    return resp


@api("GET", "/api/v1/dev/outbox", auth="none")
def dev_outbox(ctx: Ctx):
    if not ctx.settings.dev_tools_enabled or ctx.settings.email_backend != "console":
        raise ApiError(404, "not_found", "Not found")
    return {"messages": mail.read_outbox(ctx.settings, ctx.query.get("to"))}


_ = Json  # re-export guard
