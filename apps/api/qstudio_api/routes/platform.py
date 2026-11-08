"""Provider connections, billing, project import/export and the AI Copilot."""
from __future__ import annotations

import datetime as dt
import io
import json
import posixpath
import uuid
import zipfile
from typing import Literal

from pydantic import BaseModel, Field
from starlette.responses import Response

from qstudio_quantum.generators import generate
from qstudio_quantum.providers import ProviderError, get_adapter, provider_catalogue
from qstudio_quantum.qsir import Circuit

from ..db import Json
from ..http import ApiError, Ctx, api, forbidden, not_found
from ..security import SecretBox
from ..services.access import require_org_admin, require_project, require_workspace
from ..services.billing import check_project_quota, org_plan, payment_provider, usage_summary
from ..services.events import activity, audit, notify
from ..services.storage import sha256
from .jobs import load_result
from .projects import BINARY_EXT, MIME, TEXT_EXT, clean_path, file_bytes, write_file


# ================================================================== providers
class CredentialBody(BaseModel):
    provider_id: str
    label: str = Field(min_length=1, max_length=120)
    fields: dict[str, str]


class RotateBody(BaseModel):
    fields: dict[str, str]


def _split_fields(provider_id: str, fields: dict[str, str]) -> tuple[dict, dict]:
    adapter = get_adapter(provider_id)
    spec = {f["name"]: f for f in adapter.info.credential_fields}
    unknown = set(fields) - set(spec)
    if unknown:
        raise ApiError(422, "unknown_fields", f"Unknown credential fields: {sorted(unknown)}")
    secret = {k: v for k, v in fields.items() if spec[k].get("secret") == "true"}
    public = {k: v for k, v in fields.items() if spec[k].get("secret") != "true"}
    return public, secret


def _creds(ctx: Ctx, row: dict) -> dict[str, str]:
    secret = {}
    if row["secret_ciphertext"]:
        secret = json.loads(SecretBox(ctx.settings.secret_key).decrypt(bytes(row["secret_ciphertext"]), str(row["id"]).encode()))
    return {**(row["public_fields"] or {}), **secret}


@api("GET", "/api/v1/providers", auth="optional")
def providers(ctx: Ctx):
    return {"providers": provider_catalogue()}


@api("GET", "/api/v1/providers/qstudio_local/backends", auth="optional")
def local_backends(ctx: Ctx):
    return {"backends": get_adapter("qstudio_local").list_backends({})}


@api("GET", "/api/v1/workspaces/{ws_id}/provider-connections")
def list_connections(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        require_workspace(t, ctx.user_id, ctx.uuid_param("ws_id"))
        rows = t.fetch("""SELECT id, provider_id, label, public_fields, status, last_validated_at, last_validation_error,
                                 created_at, rotated_at, revoked_at, owner_user_id
                          FROM provider_credentials WHERE workspace_id = $1 AND revoked_at IS NULL ORDER BY created_at DESC""",
                       ctx.uuid_param("ws_id"))
    return {"connections": rows}


@api("POST", "/api/v1/workspaces/{ws_id}/provider-connections", body=CredentialBody)
def create_connection(ctx: Ctx):
    b: CredentialBody = ctx.body
    try:
        adapter = get_adapter(b.provider_id)
    except ProviderError as e:
        raise ApiError(422, "unsupported_provider", str(e))
    if not adapter.info.credential_fields:
        raise ApiError(422, "no_credentials", "This provider does not use credentials")
    public, secret = _split_fields(b.provider_id, b.fields)
    with ctx.tx() as t:
        ws = require_workspace(t, ctx.user_id, ctx.uuid_param("ws_id"), "provider.manage")
        cid = uuid.uuid4()
        blob = SecretBox(ctx.settings.secret_key).encrypt(json.dumps(secret).encode(), str(cid).encode()) if secret else None
        t.execute("""INSERT INTO provider_credentials (id, workspace_id, owner_user_id, provider_id, label, public_fields, secret_ciphertext)
                     VALUES ($1,$2,$3,$4,$5,$6,$7)""", cid, ws["id"], ctx.user_id, b.provider_id, b.label, Json(public), blob)
        audit(t, ctx, "provider.connected", target_type="provider_credential", target_id=cid, workspace_id=ws["id"],
              details={"provider": b.provider_id, "fields": sorted(b.fields)})
    return {"id": cid, "status": "unverified"}


def _load_cred(t, ctx: Ctx, perm: str = "project.read") -> dict:
    row = t.fetchone("SELECT * FROM provider_credentials WHERE id = $1 AND revoked_at IS NULL", ctx.uuid_param("cred_id"))
    if not row:
        raise not_found("Provider connection")
    require_workspace(t, ctx.user_id, row["workspace_id"], perm)
    return row


@api("POST", "/api/v1/provider-connections/{cred_id}/validate")
def validate_connection(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        row = _load_cred(t, ctx, "provider.manage")
    creds = _creds(ctx, row)
    try:
        info = get_adapter(row["provider_id"]).validate_credentials(creds)
        status, err = "valid", None
    except ProviderError as e:
        info, status, err = None, "invalid", str(e)
    except Exception as e:  # network errors etc. — never echo secrets
        info, status, err = None, "invalid", f"{type(e).__name__}: provider could not be reached"
    with ctx.tx() as t:
        t.execute("""UPDATE provider_credentials SET status = $2, last_validated_at = now(), last_validation_error = $3
                     WHERE id = $1""", row["id"], status, err)
        audit(t, ctx, "provider.validated", target_type="provider_credential", target_id=row["id"],
              workspace_id=row["workspace_id"], outcome="success" if status == "valid" else "failure", details={"error": err})
    return {"status": status, "error": err, "account": info}


@api("GET", "/api/v1/provider-connections/{cred_id}/backends")
def connection_backends(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        row = _load_cred(t, ctx)
    try:
        return {"backends": get_adapter(row["provider_id"]).list_backends(_creds(ctx, row)),
                "retrieved_at": dt.datetime.now(dt.timezone.utc)}
    except ProviderError as e:
        raise ApiError(502 if e.retryable else 422, e.code, str(e))
    except Exception as e:
        raise ApiError(502, "provider_unreachable", f"{type(e).__name__}: provider could not be reached")


@api("POST", "/api/v1/provider-connections/{cred_id}/rotate", body=RotateBody)
def rotate_connection(ctx: Ctx):
    with ctx.tx() as t:
        row = _load_cred(t, ctx, "provider.manage")
        public, secret = _split_fields(row["provider_id"], ctx.body.fields)
        blob = SecretBox(ctx.settings.secret_key).encrypt(json.dumps(secret).encode(), str(row["id"]).encode()) if secret else None
        t.execute("""UPDATE provider_credentials SET public_fields = public_fields || $2::jsonb,
                     secret_ciphertext = coalesce($3, secret_ciphertext), rotated_at = now(), status = 'unverified',
                     key_version = key_version + 1 WHERE id = $1""", row["id"], Json(public), blob)
        audit(t, ctx, "provider.rotated", target_type="provider_credential", target_id=row["id"], workspace_id=row["workspace_id"])
    return {"ok": True, "status": "unverified"}


@api("DELETE", "/api/v1/provider-connections/{cred_id}")
def revoke_connection(ctx: Ctx):
    with ctx.tx() as t:
        row = _load_cred(t, ctx, "provider.manage")
        t.execute("""UPDATE provider_credentials SET revoked_at = now(), status = 'revoked', secret_ciphertext = NULL
                     WHERE id = $1""", row["id"])
        audit(t, ctx, "provider.revoked", target_type="provider_credential", target_id=row["id"], workspace_id=row["workspace_id"])
    return {"ok": True}


# =================================================================== billing
@api("GET", "/api/v1/plans", auth="optional")
def plans(ctx: Ctx):
    with ctx.db.tx(readonly=True) as t:
        rows = t.fetch("SELECT id, name, description, price_monthly_cents, currency, entitlements, sort_order FROM plans WHERE active ORDER BY sort_order")
    return {"plans": rows, "payment_provider": payment_provider(ctx.settings).id}


@api("GET", "/api/v1/organisations/{org_id}/billing")
def billing(ctx: Ctx):
    oid = ctx.uuid_param("org_id")
    with ctx.tx(readonly=True) as t:
        org = require_org_admin(t, ctx.user_id, oid, billing=True)
        plan = org_plan(t, oid)
        usage = usage_summary(t, oid)
        invoices = t.fetch("SELECT * FROM invoices WHERE organisation_id = $1 ORDER BY issued_at DESC LIMIT 50", oid)
        history = t.fetch("SELECT plan_id, status, payment_provider, created_at, updated_at FROM subscriptions WHERE organisation_id = $1 ORDER BY created_at DESC", oid)
    pp = payment_provider(ctx.settings)
    return {"organisation": {"id": org["id"], "name": org["name"], "kind": org["kind"]}, "plan": plan, "usage": usage,
            "invoices": invoices, "subscription_history": history,
            "payment_provider": {"id": pp.id, "configured": pp.configured()}}


class PlanChangeBody(BaseModel):
    plan_id: Literal["free", "individual", "researcher", "institution", "enterprise"]


@api("POST", "/api/v1/organisations/{org_id}/billing/change-plan", body=PlanChangeBody)
def change_plan(ctx: Ctx):
    oid = ctx.uuid_param("org_id")
    target = ctx.body.plan_id
    with ctx.tx() as t:
        org = require_org_admin(t, ctx.user_id, oid, billing=True)
        cur = org_plan(t, oid)
        if cur["plan_id"] == target:
            raise ApiError(409, "same_plan", "The organisation is already on this plan")
        plan = t.fetchone("SELECT * FROM plans WHERE id = $1", target)
        if target == "free":
            if cur.get("payment_provider") not in (None, "none") and not cur.get("implicit"):
                t.execute("UPDATE subscriptions SET cancel_at_period_end = true, pending_plan_id = 'free' WHERE id = $1", cur["id"])
                audit(t, ctx, "billing.downgrade_scheduled", target_type="organisation", target_id=oid, organisation_id=oid)
                return {"status": "scheduled", "message": "The downgrade takes effect at the end of the current billing period."}
            t.execute("UPDATE subscriptions SET status = 'canceled' WHERE organisation_id = $1 AND status <> 'canceled'", oid)
            t.execute("INSERT INTO subscriptions (organisation_id, plan_id, status) VALUES ($1,'free','active')", oid)
            audit(t, ctx, "billing.plan_changed", target_type="organisation", target_id=oid, organisation_id=oid,
                  details={"from": cur["plan_id"], "to": "free"})
            return {"status": "active", "plan_id": "free"}
        if target in ("institution", "enterprise"):
            audit(t, ctx, "billing.sales_requested", target_type="organisation", target_id=oid, organisation_id=oid,
                  details={"plan": target})
            notify(t, ctx.user_id, "billing", f"{plan['name']} plan request received",
                   "Institutional and enterprise subscriptions are arranged with the QIRIS team; we will contact you.",
                   None, None, f"sales-{oid}-{target}")
            return {"status": "contact_sales", "message": "Institutional and enterprise plans are activated by the QIRIS team "
                    "after a contract is agreed. Your request has been recorded."}
    pp = payment_provider(ctx.settings)
    if not pp.configured():
        raise ApiError(503, "payments_not_configured", "Online payments are not configured for this deployment, so paid "
                       "plans cannot be activated. No charge was made and your plan is unchanged.")
    out = pp.checkout(ctx.settings, org, target, ctx.user["email"])
    with ctx.tx() as t:
        audit(t, ctx, "billing.checkout_started", target_type="organisation", target_id=oid, organisation_id=oid,
              details={"plan": target, "provider": pp.id})
    return {"status": "checkout", **out}


def _apply_webhook(ctx: Ctx, provider: str, event: dict) -> dict:
    with ctx.db.tx() as t:
        if provider == "stripe":
            obj = event.get("data", {}).get("object", {})
            meta = obj.get("metadata") or {}
            et = event.get("type", "")
            if et.startswith("customer.subscription.") and meta.get("organisation_id"):
                status = {"active": "active", "trialing": "trialing", "past_due": "past_due", "canceled": "canceled",
                          "incomplete": "incomplete", "unpaid": "past_due"}.get(obj.get("status"), "incomplete")
                end = dt.datetime.fromtimestamp(obj["current_period_end"], dt.timezone.utc) if obj.get("current_period_end") else None
                t.fetchval("SELECT app_apply_subscription($1::uuid,$2,$3,'stripe',$4,$5)", meta["organisation_id"],
                           meta.get("plan_id", "individual"), status, obj.get("id"), end)
            elif et == "invoice.paid" and (obj.get("subscription_details") or {}).get("metadata", {}).get("organisation_id"):
                org = obj["subscription_details"]["metadata"]["organisation_id"]
                t.execute("SELECT app_record_invoice($1::uuid,'stripe',$2,$3,$4,'paid',$5)", org, obj.get("id"),
                          int(obj.get("amount_paid", 0)), (obj.get("currency") or "usd").upper(), Json(obj))
        elif provider == "razorpay":
            ent = event.get("payload", {}).get("subscription", {}).get("entity", {})
            notes = ent.get("notes") or {}
            if notes.get("organisation_id"):
                status = {"active": "active", "authenticated": "incomplete", "pending": "past_due", "halted": "past_due",
                          "cancelled": "canceled", "completed": "canceled"}.get(ent.get("status"), "incomplete")
                end = dt.datetime.fromtimestamp(ent["current_end"], dt.timezone.utc) if ent.get("current_end") else None
                t.fetchval("SELECT app_apply_subscription($1::uuid,$2,$3,'razorpay',$4,$5)", notes["organisation_id"],
                           notes.get("plan_id", "individual"), status, ent.get("id"), end)
        t.execute("""INSERT INTO audit_logs (action, target_type, target_id, details, request_id)
                     VALUES ('billing.webhook', 'payment_provider', $1, $2, $3)""", provider,
                  Json({"type": event.get("type") or event.get("event")}), ctx.request_id)
    return {"received": True}


@api("POST", "/api/v1/billing/webhooks/stripe", auth="none", csrf=False)
def stripe_webhook(ctx: Ctx):
    from ..services.billing import StripeProvider
    p = StripeProvider(ctx.settings)
    if not p.configured():
        raise ApiError(404, "not_configured", "Stripe is not configured")
    return _apply_webhook(ctx, "stripe", p.verify_webhook(ctx.raw_body, dict(ctx.request.headers)))


@api("POST", "/api/v1/billing/webhooks/razorpay", auth="none", csrf=False)
def razorpay_webhook(ctx: Ctx):
    from ..services.billing import RazorpayProvider
    p = RazorpayProvider(ctx.settings)
    if not p.configured():
        raise ApiError(404, "not_configured", "Razorpay is not configured")
    return _apply_webhook(ctx, "razorpay", p.verify_webhook(ctx.raw_body, dict(ctx.request.headers)))


# ============================================================= import/export
@api("GET", "/api/v1/projects/{project_id}/export")
def export_project(ctx: Ctx):
    include_results = ctx.query.get("results", "1") == "1"
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        if "export" not in p["my_permissions"]:
            raise forbidden("Your role does not allow exports")
        files = t.fetch("SELECT * FROM project_files WHERE project_id = $1 AND deleted_at IS NULL ORDER BY path", p["id"])
        circuits = t.fetch("SELECT * FROM circuits WHERE project_id = $1 AND deleted_at IS NULL ORDER BY name", p["id"])
        exps = t.fetch("SELECT * FROM experiments WHERE project_id = $1 ORDER BY created_at", p["id"])
        jobs = t.fetch("SELECT * FROM execution_jobs WHERE project_id = $1 ORDER BY created_at", p["id"]) if include_results else []
        results = {str(j["id"]): load_result(t, j["id"]) for j in jobs}
        audit(t, ctx, "export.project", target_type="project", target_id=p["id"], workspace_id=p["workspace_id"])
    buf = io.BytesIO()
    manifest = {"format": "qstudio-project", "format_version": 1, "exported_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                "project": {k: p[k] for k in ("id", "name", "description", "framework", "tags", "runtime", "created_at")},
                "files": [], "circuits": [], "experiments": [], "warnings": [],
                "note": "Secrets, provider credentials and access tokens are never included in exports."}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            data = file_bytes(f)
            z.writestr(f"files/{f['path']}", data)
            manifest["files"].append({"path": f["path"], "sha256": sha256(data), "size": len(data)})
        for c in circuits:
            base = f"circuits/{c['id']}"
            z.writestr(f"{base}.qsir.json", json.dumps(c["qsir"], indent=2))
            entry = {"id": str(c["id"]), "name": c["name"], "content_hash": c["content_hash"], "version": c["version"], "exports": {}}
            circ = Circuit.from_dict(c["qsir"])
            for tgt in ("openqasm2", "openqasm3", "qiskit"):
                g = generate(circ, tgt)
                ext = "qasm" if tgt.startswith("openqasm") else "py"
                z.writestr(f"{base}.{tgt}.{ext}", g.code)
                entry["exports"][tgt] = {"fidelity": g.fidelity, "warnings": g.warnings}
                if g.fidelity in ("partial", "unsupported"):
                    manifest["warnings"].append(f"Circuit '{c['name']}' → {tgt}: {g.fidelity}")
            manifest["circuits"].append(entry)
        for e in exps:
            ej = [j for j in jobs if j["experiment_id"] == e["id"]]
            manifest["experiments"].append({"id": str(e["id"]), "name": e["name"], "jobs": [str(j["id"]) for j in ej]})
            for j in ej:
                d = f"experiments/{e['id']}/{j['id']}"
                spec = dict(j["spec"])
                spec.pop("credential_id", None)
                z.writestr(f"{d}/job-metadata.json", json.dumps({k: v for k, v in j.items() if k not in ("spec",)}, default=str, indent=2))
                z.writestr(f"{d}/parameters.json", json.dumps(spec, default=str, indent=2))
                if j.get("environment"):
                    z.writestr(f"{d}/environment.lock", json.dumps(j["environment"], indent=2))
                if results.get(str(j["id"])):
                    z.writestr(f"{d}/results/result.json", json.dumps(results[str(j["id"])], default=str, indent=2))
        z.writestr("manifest.json", json.dumps(manifest, default=str, indent=2))
        z.writestr("project.qstudio", json.dumps({"name": p["name"], "framework": p["framework"], "format_version": 1}))
    name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in p["name"])[:60]
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}.qstudio.zip"'})


class ImportBody(BaseModel):
    workspace_id: str
    archive_base64: str = Field(max_length=30_000_000)
    name: str | None = Field(default=None, max_length=120)


MAX_IMPORT_FILES = 2000
MAX_IMPORT_BYTES = 50 * 1024 * 1024


@api("POST", "/api/v1/projects/import", body=ImportBody)
def import_project(ctx: Ctx):
    import base64
    raw = base64.b64decode(ctx.body.archive_base64)
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise ApiError(422, "invalid_archive", "Not a valid ZIP archive")
    infos = z.infolist()
    if len(infos) > MAX_IMPORT_FILES:
        raise ApiError(413, "archive_too_large", "Archive contains too many entries")
    if sum(i.file_size for i in infos) > MAX_IMPORT_BYTES:
        raise ApiError(413, "archive_too_large", "Archive expands beyond the 50 MB import limit")
    rejected, files, circuits = [], {}, []
    manifest = {}
    for info in infos:
        name = info.filename
        if info.is_dir():
            continue
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            rejected.append({"entry": name, "reason": "symbolic links are not allowed"})
            continue
        if name.startswith("/") or ".." in name.split("/") or "\\" in name:
            rejected.append({"entry": name, "reason": "path traversal"})
            continue
        if name == "manifest.json":
            manifest = json.loads(z.read(info))
        elif name.startswith("files/"):
            try:
                path = clean_path(name[len("files/"):])
            except ApiError as e:
                rejected.append({"entry": name, "reason": e.message})
                continue
            files[path] = z.read(info)
        elif name.startswith("circuits/") and name.endswith(".qsir.json"):
            try:
                circuits.append(Circuit.from_dict(json.loads(z.read(info))))
            except Exception as e:  # noqa: BLE001
                rejected.append({"entry": name, "reason": f"invalid QSIR: {e}"})
        elif not name.startswith("experiments/") and name != "project.qstudio":
            try:
                path = clean_path(name)
                files[path] = z.read(info)
            except ApiError as e:
                rejected.append({"entry": name, "reason": e.message})
    pname = ctx.body.name or (manifest.get("project") or {}).get("name") or "Imported project"
    with ctx.tx() as t:
        ws = require_workspace(t, ctx.user_id, uuid.UUID(ctx.body.workspace_id), "project.create")
        check_project_quota(t, ws["organisation_id"])
        base = pname
        k = 1
        while t.fetchval("SELECT 1 FROM projects WHERE workspace_id = $1 AND lower(name) = lower($2) AND deleted_at IS NULL", ws["id"], pname):
            k += 1
            pname = f"{base} ({k})"
        p = t.fetchone("""INSERT INTO projects (workspace_id, owner_id, name, description, framework, template)
                          VALUES ($1,$2,$3,$4,$5,'import') RETURNING *""", ws["id"], ctx.user_id, pname,
                       (manifest.get("project") or {}).get("description", ""),
                       (manifest.get("project") or {}).get("framework", "qiskit") if (manifest.get("project") or {}).get("framework")
                       in ("qiskit", "pennylane", "cirq", "openqasm", "python") else "qiskit")
        for path, data in files.items():
            ext = posixpath.splitext(path)[1].lower()
            mime = MIME.get(ext) or BINARY_EXT.get(ext, "text/plain")
            try:
                write_file(t, ctx, p, path, data, mime, None, create_only=True)
            except ApiError as e:
                rejected.append({"entry": path, "reason": e.message})
        for c in circuits:
            doc = c.to_dict()
            cid = t.fetchval("""INSERT INTO circuits (project_id, workspace_id, name, qsir, source_framework, content_hash, created_by)
                                VALUES ($1,$2,$3,$4,'import',$5,$6) RETURNING id""", p["id"], ws["id"], c.name, Json(doc),
                             c.content_hash(), ctx.user_id)
            t.execute("""INSERT INTO circuit_versions (circuit_id, workspace_id, version, qsir, content_hash, message, author_id)
                         VALUES ($1,$2,1,$3,$4,'Imported',$5)""", cid, ws["id"], Json(doc), c.content_hash(), ctx.user_id)
        activity(t, p, ctx.user_id, "project.imported", {"files": len(files), "circuits": len(circuits), "rejected": len(rejected)})
        audit(t, ctx, "project.imported", target_type="project", target_id=p["id"], workspace_id=ws["id"],
              details={"rejected": rejected[:50]})
    return {"project_id": p["id"], "imported_files": len(files) - len([r for r in rejected if r["entry"] in files]),
            "imported_circuits": len(circuits), "rejected": rejected}


# =================================================================== copilot
class CopilotBody(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    context: dict = Field(default_factory=dict)  # {file_path, selection, circuit_id, job_id}


SYSTEM_PROMPT = ("You are the Q-Studio Quantum Copilot, assisting with quantum software (Qiskit, PennyLane, Cirq, "
                 "OpenQASM). Be precise. State assumptions, framework versions and unsupported operations. Never claim a "
                 "result was executed: you only propose code and explanations. Do not overstate quantum advantage.")


@api("GET", "/api/v1/copilot/status")
def copilot_status(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        consent = t.fetchone("SELECT granted FROM consents WHERE user_id = $1 AND kind = 'ai_data' ORDER BY created_at DESC LIMIT 1", ctx.user_id)
    return {"configured": ctx.settings.copilot_enabled, "provider": "anthropic" if ctx.settings.copilot_enabled else None,
            "model": ctx.settings.copilot_model or None, "consent": bool(consent and consent["granted"]),
            "message": None if ctx.settings.copilot_enabled else
            "The AI Copilot is not configured for this deployment (ANTHROPIC_API_KEY and QSTUDIO_COPILOT_MODEL are unset)."}


@api("GET", "/api/v1/projects/{project_id}/copilot")
def copilot_history(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        rows = t.fetch("""SELECT id, role, content, context, provider, model, created_at FROM copilot_messages
                          WHERE project_id = $1 AND user_id = $2 ORDER BY created_at""", p["id"], ctx.user_id)
    return {"messages": rows}


@api("DELETE", "/api/v1/projects/{project_id}/copilot")
def copilot_clear(ctx: Ctx):
    with ctx.tx() as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        n = t.execute("DELETE FROM copilot_messages WHERE project_id = $1 AND user_id = $2", p["id"], ctx.user_id)
    return {"deleted": n}


@api("POST", "/api/v1/projects/{project_id}/copilot", body=CopilotBody)
def copilot_ask(ctx: Ctx):
    import requests
    s = ctx.settings
    if not s.copilot_enabled:
        raise ApiError(503, "copilot_not_configured", "The AI Copilot is not configured for this deployment.")
    b: CopilotBody = ctx.body
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        consent = t.fetchone("SELECT granted FROM consents WHERE user_id = $1 AND kind = 'ai_data' ORDER BY created_at DESC LIMIT 1", ctx.user_id)
        if not consent or not consent["granted"]:
            raise ApiError(412, "consent_required", "Allow sending selected project context to the AI provider in Settings first.")
        sent_context = []
        if b.context.get("file_path"):
            f = t.fetchone("SELECT * FROM project_files WHERE project_id = $1 AND path = $2 AND deleted_at IS NULL",
                           p["id"], clean_path(b.context["file_path"]))
            if f and f["content"] is not None:
                sent_context.append(f"File {f['path']}:\n```\n{f['content'][:20000]}\n```")
        if b.context.get("selection"):
            sent_context.append(f"Selected code:\n```\n{str(b.context['selection'])[:8000]}\n```")
        if b.context.get("circuit_id"):
            c = t.fetchone("SELECT name, qsir FROM circuits WHERE id = $1::uuid AND project_id = $2", b.context["circuit_id"], p["id"])
            if c:
                sent_context.append(f"Circuit '{c['name']}' (OpenQASM 3):\n```\n{generate(Circuit.from_dict(c['qsir']), 'openqasm3').code}\n```")
        history = t.fetch("""SELECT role, content FROM copilot_messages WHERE project_id = $1 AND user_id = $2
                             ORDER BY created_at DESC LIMIT 10""", p["id"], ctx.user_id)[::-1]
    msgs = [{"role": h["role"], "content": h["content"]} for h in history]
    msgs.append({"role": "user", "content": "\n\n".join(sent_context + [b.message])})
    r = requests.post("https://api.anthropic.com/v1/messages", timeout=60,
                      headers={"x-api-key": s.anthropic_api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                      json={"model": s.copilot_model, "max_tokens": 1500, "system": SYSTEM_PROMPT, "messages": msgs})
    if r.status_code != 200:
        raise ApiError(502, "copilot_provider_error", f"The AI provider returned HTTP {r.status_code}")
    answer = "".join(part.get("text", "") for part in r.json().get("content", []) if part.get("type") == "text")
    with ctx.tx() as t:
        meta = {"files": [b.context.get("file_path")] if b.context.get("file_path") else [],
                "circuit_id": b.context.get("circuit_id"), "selection_chars": len(str(b.context.get("selection") or ""))}
        t.execute("""INSERT INTO copilot_messages (project_id, workspace_id, user_id, role, content, context)
                     VALUES ($1,$2,$3,'user',$4,$5)""", p["id"], p["workspace_id"], ctx.user_id, b.message, Json(meta))
        t.execute("""INSERT INTO copilot_messages (project_id, workspace_id, user_id, role, content, context, provider, model)
                     VALUES ($1,$2,$3,'assistant',$4,$5,'anthropic',$6)""", p["id"], p["workspace_id"], ctx.user_id, answer,
                  Json({"ai_generated": True}), s.copilot_model)
        t.execute("""INSERT INTO usage_records (organisation_id, workspace_id, user_id, meter, quantity)
                     SELECT organisation_id, id, $2, 'ai_calls', 1 FROM workspaces WHERE id = $1""", p["workspace_id"], ctx.user_id)
    return {"answer": answer, "ai_generated": True, "context_sent": meta,
            "notice": "AI-generated suggestion. Review before use; it has not been executed or validated."}


_ = (TEXT_EXT, activity)
