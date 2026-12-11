"""Authentication: registration, verification, login, lockout, reset, sessions, CSRF, MFA, API keys."""
import re
import time

import pytest
import requests

from conftest import Client

pytestmark = pytest.mark.integration


def outbox(stack, email, kind):
    msgs = requests.get(stack["base"] + "/api/v1/dev/outbox", params={"to": email}).json()["messages"]
    m = next(m for m in msgs if m["kind"] == kind)
    return re.search(r"token=([\w-]+)", m["action_url"]).group(1)


def otp_from_outbox(stack, email):
    msgs = requests.get(stack["base"] + "/api/v1/dev/outbox", params={"to": email}).json()["messages"]
    m = next(m for m in msgs if m["kind"] == "email_otp")
    return re.search(r"code is (\d{6})", m["text"]).group(1)


def test_unverified_user_is_restricted(stack):
    c = Client(stack["base"]).register(stack, verify=False)
    login = c.req("POST", "/auth/login", json={"email": c.email, "password": "Correct-Horse-Battery-9"})
    assert login.status_code == 403 and login.json()["error"]["code"] == "email_unverified"
    r = c.req("GET", "/projects")
    assert r.status_code == 403 and r.json()["error"]["code"] == "email_unverified"
    assert c.req("POST", "/auth/resend-verification").status_code == 200


def test_register_verify_login_logout(stack):
    c = Client(stack["base"]).register(stack)
    assert c.user["status"] == "active" and c.workspace
    c.ok("POST", "/auth/logout")
    assert c.req("GET", "/projects").status_code == 401
    r = c.req("POST", "/auth/login", json={"email": c.email, "password": "Correct-Horse-Battery-9"})
    assert r.status_code == 200
    c.csrf = r.json()["csrf_token"]
    assert c.req("GET", "/projects").status_code == 200


def test_passwordless_email_otp_login(stack):
    registered = Client(stack["base"]).register(stack)
    c = Client(stack["base"])
    # The response is intentionally identical for unknown and known addresses.
    assert c.req("POST", "/auth/request-otp", json={"email": "nobody@example.com"}).status_code == 200
    assert c.req("POST", "/auth/request-otp", json={"email": registered.email}).status_code == 200
    code = otp_from_outbox(stack, registered.email)
    r = c.req("POST", "/auth/verify-otp", json={"email": registered.email, "code": code})
    assert r.status_code == 200
    c.csrf = r.json()["csrf_token"]
    assert c.req("GET", "/projects").status_code == 200
    assert c.req("POST", "/auth/verify-otp", json={"email": registered.email, "code": code}).status_code == 401


def test_weak_password_and_duplicate_email(stack):
    c = Client(stack["base"])
    r = c.req("POST", "/auth/register", json={"email": "weak@example.com", "password": "short", "display_name": "x", "accept_terms": True})
    assert r.status_code == 422
    u = Client(stack["base"]).register(stack)
    r = c.req("POST", "/auth/register", json={"email": u.email.upper(), "password": "Another-Good-Password-1", "display_name": "x", "accept_terms": True})
    assert r.status_code == 409


def test_lockout_after_failed_attempts(stack):
    u = Client(stack["base"]).register(stack)
    c = Client(stack["base"])
    for _ in range(5):
        assert c.req("POST", "/auth/login", json={"email": u.email, "password": "wrong-password-123"}).status_code == 401
    r = c.req("POST", "/auth/login", json={"email": u.email, "password": "Correct-Horse-Battery-9"})
    assert r.status_code == 423


def test_password_reset_does_not_enumerate_and_revokes_sessions(stack):
    c = Client(stack["base"])
    a = c.req("POST", "/auth/forgot-password", json={"email": "nobody-here@example.com"}).json()
    u = Client(stack["base"]).register(stack)
    b = c.req("POST", "/auth/forgot-password", json={"email": u.email}).json()
    assert a == b
    tok = outbox(stack, u.email, "reset_password")
    assert c.req("POST", "/auth/reset-password", json={"token": tok, "password": "Brand-New-Password-77"}).status_code == 200
    assert u.req("GET", "/projects").status_code == 401  # old session revoked
    assert c.req("POST", "/auth/reset-password", json={"token": tok, "password": "Brand-New-Password-78"}).status_code == 400  # single use


def test_csrf_required_for_cookie_sessions(stack):
    u = Client(stack["base"]).register(stack)
    csrf, u.csrf = u.csrf, None
    r = u.req("POST", "/projects", json={"workspace_id": u.workspace, "name": "x"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"
    u.csrf = "forged"
    assert u.req("POST", "/projects", json={"workspace_id": u.workspace, "name": "x"}).status_code == 403
    u.csrf = csrf
    assert u.req("POST", "/projects", json={"workspace_id": u.workspace, "name": "x", "template": "blank"}).status_code == 200


def test_totp_mfa_flow(stack):
    from qstudio_api.security import totp_code
    u = Client(stack["base"]).register(stack)
    secret = u.ok("POST", "/auth/mfa/setup")["secret"]
    assert u.req("POST", "/auth/mfa/enable", json={"code": "000000" if totp_code(secret) != "000000" else "111111"}).status_code == 400
    u.ok("POST", "/auth/mfa/enable", json={"code": totp_code(secret)})
    c = Client(stack["base"])
    r = c.req("POST", "/auth/login", json={"email": u.email, "password": "Correct-Horse-Battery-9"})
    assert r.json()["error"]["code"] == "mfa_required"
    r = c.req("POST", "/auth/login", json={"email": u.email, "password": "Correct-Horse-Battery-9", "totp": totp_code(secret)})
    assert r.status_code == 200


def test_api_key_scopes_and_revocation(stack):
    u = Client(stack["base"]).register(stack)
    k = u.ok("POST", "/me/api-keys", json={"name": "ci", "scopes": ["read"]})
    h = {"Authorization": f"Bearer {k['key']}"}
    assert requests.get(stack["base"] + "/api/v1/projects", headers=h).status_code == 200
    r = requests.post(stack["base"] + "/api/v1/projects", headers=h, json={"workspace_id": u.workspace, "name": "via key"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "insufficient_scope"
    u.ok("DELETE", f"/me/api-keys/{k['id']}")
    assert requests.get(stack["base"] + "/api/v1/projects", headers=h).status_code == 401


def test_session_listing_and_revocation(stack):
    u = Client(stack["base"]).register(stack)
    other = Client(stack["base"])
    r = other.req("POST", "/auth/login", json={"email": u.email, "password": "Correct-Horse-Battery-9"})
    other.csrf = r.json()["csrf_token"]
    sessions = u.ok("GET", "/auth/sessions")["sessions"]
    assert len(sessions) == 2
    target = next(s for s in sessions if not s["current"])
    u.ok("DELETE", f"/auth/sessions/{target['id']}")
    assert other.req("GET", "/projects").status_code == 401


def test_security_headers(stack):
    r = requests.get(stack["base"] + "/api/v1/auth/session")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert r.headers["Cache-Control"] == "no-store"
