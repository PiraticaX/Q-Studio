"""Plans, entitlements, quotas and payment-provider abstraction.

Billing is server-authoritative: a paid plan becomes active only after the
payment provider confirms it (verified webhook).  Without a configured
provider, upgrades to paid plans are refused — never faked.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from typing import Any

from ..config import Settings
from ..db import Tx
from ..http import ApiError


def org_plan(t: Tx, org_id: uuid.UUID) -> dict[str, Any]:
    row = t.fetchone("""SELECT s.*, p.name AS plan_name, p.entitlements FROM subscriptions s JOIN plans p ON p.id = s.plan_id
                        WHERE s.organisation_id = $1 AND s.status IN ('active','trialing','past_due')
                        ORDER BY s.created_at DESC LIMIT 1""", org_id)
    if row is None:
        p = t.fetchone("SELECT * FROM plans WHERE id = 'free'")
        return {"plan_id": "free", "plan_name": p["name"], "entitlements": p["entitlements"], "status": "active",
                "seats": 1, "implicit": True}
    return row


def usage_summary(t: Tx, org_id: uuid.UUID) -> dict[str, Any]:
    rows = t.fetch("""SELECT meter, coalesce(sum(quantity),0) AS total FROM usage_records
                      WHERE organisation_id = $1 AND recorded_at >= date_trunc('month', now()) GROUP BY meter""", org_id)
    month = {r["meter"]: float(r["total"]) for r in rows}
    today = t.fetchval("""SELECT count(*) FROM execution_jobs WHERE organisation_id = $1 AND created_at >= date_trunc('day', now())""", org_id)
    running = t.fetchval("""SELECT count(*) FROM execution_jobs WHERE organisation_id = $1
                            AND status IN ('queued','validating','provisioning','compiling','submitted','running','collecting')""", org_id)
    storage = t.fetchval("""SELECT coalesce(sum(f.size_bytes),0) FROM project_files f JOIN projects p ON p.id = f.project_id
                            JOIN workspaces w ON w.id = p.workspace_id WHERE w.organisation_id = $1 AND f.deleted_at IS NULL""", org_id)
    projects = t.fetchval("""SELECT count(*) FROM projects p JOIN workspaces w ON w.id = p.workspace_id
                             WHERE w.organisation_id = $1 AND p.deleted_at IS NULL""", org_id)
    seats = t.fetchval("SELECT count(*) FROM organisation_members WHERE organisation_id = $1 AND status='active'", org_id)
    return {"month": month, "jobs_today": int(today or 0), "jobs_active": int(running or 0),
            "storage_bytes": int(storage or 0), "projects": int(projects or 0), "seats_used": int(seats or 0)}


def check_job_quota(t: Tx, org_id: uuid.UUID, num_qubits: int, shots: int, method: str, hardware: bool) -> dict:
    plan = org_plan(t, org_id)
    e = plan["entitlements"]
    u = usage_summary(t, org_id)
    def lim(k):  # None = unlimited
        return e.get(k)
    if hardware and not e.get("hardware_jobs"):
        raise ApiError(402, "plan_limit", f"The {plan['plan_name']} plan does not include hardware jobs")
    if lim("jobs_per_day") is not None and u["jobs_today"] >= lim("jobs_per_day"):
        raise ApiError(429, "quota_exceeded", f"Daily job quota reached ({lim('jobs_per_day')} jobs)")
    if lim("concurrent_jobs") is not None and u["jobs_active"] >= lim("concurrent_jobs"):
        raise ApiError(429, "concurrency_limit", f"At most {lim('concurrent_jobs')} jobs may run concurrently on this plan")
    if lim("max_shots") is not None and shots > lim("max_shots"):
        raise ApiError(402, "plan_limit", f"Shots above {lim('max_shots')} require a higher plan")
    qlim = lim("max_density_qubits") if method == "density_matrix" else lim("max_statevector_qubits")
    if qlim is not None and num_qubits > qlim:
        raise ApiError(402, "plan_limit", f"{method} simulation is limited to {qlim} qubits on the {plan['plan_name']} plan")
    return {"plan": plan["plan_id"], "timeout_seconds": e.get("job_timeout_seconds") or 60}


def check_project_quota(t: Tx, org_id: uuid.UUID) -> None:
    plan = org_plan(t, org_id)
    limit = plan["entitlements"].get("max_projects")
    if limit is not None and usage_summary(t, org_id)["projects"] >= limit:
        raise ApiError(402, "plan_limit", f"The {plan['plan_name']} plan allows {limit} projects")


# ------------------------------------------------------------ payment providers
class PaymentProvider:
    id = "none"

    def configured(self) -> bool:
        return False

    def checkout(self, settings: Settings, org: dict, plan_id: str, customer_email: str) -> dict:
        raise ApiError(503, "payments_not_configured",
                       "No payment provider is configured for this deployment. Paid plans cannot be activated.")

    def verify_webhook(self, raw: bytes, headers: dict) -> dict:
        raise ApiError(400, "invalid_webhook", "Webhook not supported")


class StripeProvider(PaymentProvider):
    id = "stripe"

    def __init__(self, settings: Settings):
        self.s = settings
        self.prices = dict(p.split("=", 1) for p in settings.stripe_prices.split(",") if "=" in p)

    def configured(self) -> bool:
        return bool(self.s.stripe_secret_key and self.s.stripe_webhook_secret)

    def checkout(self, settings, org, plan_id, customer_email):
        import requests
        price = self.prices.get(plan_id)
        if not price:
            raise ApiError(400, "plan_not_purchasable", f"No Stripe price configured for plan '{plan_id}'")
        r = requests.post("https://api.stripe.com/v1/checkout/sessions", auth=(self.s.stripe_secret_key, ""), timeout=20,
                          data={"mode": "subscription", "line_items[0][price]": price, "line_items[0][quantity]": 1,
                                "customer_email": customer_email, "client_reference_id": str(org["id"]),
                                "metadata[organisation_id]": str(org["id"]), "metadata[plan_id]": plan_id,
                                "subscription_data[metadata][organisation_id]": str(org["id"]),
                                "subscription_data[metadata][plan_id]": plan_id,
                                "success_url": f"{settings.public_url}/app/billing?checkout=success",
                                "cancel_url": f"{settings.public_url}/app/billing?checkout=cancelled"})
        if r.status_code != 200:
            raise ApiError(502, "payment_provider_error", "Stripe rejected the checkout request")
        return {"provider": "stripe", "redirect_url": r.json()["url"]}

    def verify_webhook(self, raw: bytes, headers: dict) -> dict:
        sig = headers.get("stripe-signature", "")
        parts = dict(p.split("=", 1) for p in sig.split(",") if "=" in p)
        ts, v1 = parts.get("t"), parts.get("v1")
        if not ts or not v1 or abs(time.time() - int(ts)) > 300:
            raise ApiError(400, "invalid_webhook", "Stale or malformed signature")
        expected = hmac.new(self.s.stripe_webhook_secret.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, v1):
            raise ApiError(400, "invalid_webhook", "Signature mismatch")
        return json.loads(raw)


class RazorpayProvider(PaymentProvider):
    id = "razorpay"

    def __init__(self, settings: Settings):
        self.s = settings
        self.plans = dict(p.split("=", 1) for p in settings.razorpay_plans.split(",") if "=" in p)

    def configured(self) -> bool:
        return bool(self.s.razorpay_key_id and self.s.razorpay_key_secret and self.s.razorpay_webhook_secret)

    def checkout(self, settings, org, plan_id, customer_email):
        import requests
        rp_plan = self.plans.get(plan_id)
        if not rp_plan:
            raise ApiError(400, "plan_not_purchasable", f"No Razorpay plan configured for '{plan_id}'")
        r = requests.post("https://api.razorpay.com/v1/subscriptions", timeout=20,
                          auth=(self.s.razorpay_key_id, self.s.razorpay_key_secret),
                          json={"plan_id": rp_plan, "total_count": 12, "customer_notify": 1,
                                "notes": {"organisation_id": str(org["id"]), "plan_id": plan_id}})
        if r.status_code not in (200, 201):
            raise ApiError(502, "payment_provider_error", "Razorpay rejected the subscription request")
        return {"provider": "razorpay", "redirect_url": r.json().get("short_url")}

    def verify_webhook(self, raw: bytes, headers: dict) -> dict:
        sig = headers.get("x-razorpay-signature", "")
        expected = hmac.new(self.s.razorpay_webhook_secret.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            raise ApiError(400, "invalid_webhook", "Signature mismatch")
        return json.loads(raw)


def payment_provider(settings: Settings) -> PaymentProvider:
    for p in (StripeProvider(settings), RazorpayProvider(settings)):
        if p.configured():
            return p
    return PaymentProvider()
