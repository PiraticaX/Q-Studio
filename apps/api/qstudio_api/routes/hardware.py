"""Hardware control plane: backend discovery and calibration snapshots, rate cards, budgets
and cost estimates.

All provider reads go through the adapter with the workspace's encrypted connection; snapshots
are stored with their retrieval time so the UI can show how fresh they are.  Q-Studio never
synthesises calibration values or prices.
"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from qstudio_quantum.providers import ProviderError, get_adapter, redact_text, scrub

from ..db import Json
from ..http import ApiError, Ctx, api, not_found
from ..services.access import require_project, require_workspace
from ..services.costs import ESTIMATE_DISCLAIMER, committed_spend, compute_estimate, evaluate_budgets, jsonable
from ..services.events import audit
from .platform import _creds, _load_cred, secret_values

SNAPSHOT_STALE_SECONDS = 6 * 3600


def _provider_call(row: dict, creds: dict, fn, *args):
    try:
        return fn(*args)
    except ProviderError as e:
        msg = redact_text(str(e), secret_values(row, creds))
        raise ApiError(502 if e.retryable else (501 if e.code == "not_supported" else 422), e.code, msg)
    except Exception as e:  # noqa: BLE001 - never echo provider exceptions (may contain identifiers or secrets)
        raise ApiError(502, "provider_unreachable", f"{type(e).__name__}: provider could not be reached")


def _snapshot_out(r: dict | None) -> dict | None:
    if not r:
        return None
    age = (dt.datetime.now(dt.timezone.utc) - r["retrieved_at"]).total_seconds()
    return {"id": r["id"], "backend_id": r["backend_id"], "kind": r["kind"], "data": r["data"],
            "retrieved_at": r["retrieved_at"], "age_seconds": int(age), "stale": age > SNAPSHOT_STALE_SECONDS}


# ------------------------------------------------------------------ discovery
@api("GET", "/api/v1/provider-connections/{cred_id}/backends")
def cached_backends(ctx: Ctx):
    """Latest stored discovery snapshot per backend (no provider call)."""
    with ctx.tx(readonly=True) as t:
        row = _load_cred(t, ctx)
        rows = t.fetch("""SELECT DISTINCT ON (backend_id) * FROM provider_backend_snapshots
                          WHERE credential_id = $1 AND kind = 'discovery'
                          ORDER BY backend_id, retrieved_at DESC""", row["id"])
    snaps = [_snapshot_out(r) for r in rows]
    backends = [{**s["data"], "retrieved_at": s["retrieved_at"], "stale": s["stale"]} for s in snaps]
    latest = max((s["retrieved_at"] for s in snaps), default=None)
    return {"backends": backends, "retrieved_at": latest, "cached": True,
            "stale": any(s["stale"] for s in snaps) if snaps else None}


@api("POST", "/api/v1/provider-connections/{cred_id}/backends/refresh", scope="jobs")
def refresh_backends(ctx: Ctx):
    """Live backend discovery; each backend is stored as a timestamped snapshot."""
    with ctx.tx(readonly=True) as t:
        row = _load_cred(t, ctx)
    creds = _creds(ctx, row)
    adapter = get_adapter(row["provider_id"])
    items = _provider_call(row, creds, adapter.list_backends, creds)
    secrets = secret_values(row, creds)
    with ctx.tx() as t:
        for b in items:
            data = scrub({k: v for k, v in b.items() if k != "raw"}, secrets)
            t.execute("""INSERT INTO provider_backend_snapshots (workspace_id, credential_id, provider_id, backend_id, kind,
                           data, raw, retrieved_by) VALUES ($1,$2,$3,$4,'discovery',$5,$6,$7)""",
                      row["workspace_id"], row["id"], row["provider_id"], str(b["id"]), Json(data),
                      Json(scrub(b.get("raw"), secrets)) if b.get("raw") is not None else None, ctx.user_id)
        audit(t, ctx, "provider.backends_refreshed", target_type="provider_credential", target_id=row["id"],
              workspace_id=row["workspace_id"], details={"count": len(items)})
    return {"backends": items, "retrieved_at": dt.datetime.now(dt.timezone.utc), "cached": False}


@api("GET", "/api/v1/provider-connections/{cred_id}/backend")
def backend_detail(ctx: Ctx):
    backend = ctx.query.get("backend") or ""
    if not backend:
        raise ApiError(422, "missing_backend", "Pass ?backend=<id>")
    with ctx.tx(readonly=True) as t:
        row = _load_cred(t, ctx)
        out = {}
        for kind in ("discovery", "calibration"):
            r = t.fetchone("""SELECT * FROM provider_backend_snapshots WHERE credential_id = $1 AND backend_id = $2
                              AND kind = $3 ORDER BY retrieved_at DESC LIMIT 1""", row["id"], backend, kind)
            out[kind] = _snapshot_out(r)
        history = t.fetch("""SELECT id, retrieved_at FROM provider_backend_snapshots WHERE credential_id = $1
                             AND backend_id = $2 AND kind = 'calibration' ORDER BY retrieved_at DESC LIMIT 20""",
                          row["id"], backend)
    caps = get_adapter(row["provider_id"]).info.capabilities
    return {"backend_id": backend, "provider_id": row["provider_id"], "details": out["discovery"],
            "calibration": out["calibration"], "calibration_history": history,
            "calibration_supported": bool(caps.calibration_data)}


class RefreshBody(BaseModel):
    backend: str = Field(min_length=1, max_length=500)
    kind: Literal["details", "calibration"] = "details"


@api("POST", "/api/v1/provider-connections/{cred_id}/backend/refresh", body=RefreshBody, scope="jobs")
def refresh_backend(ctx: Ctx):
    """Fetch backend details or a calibration snapshot from the provider and store it."""
    b: RefreshBody = ctx.body
    with ctx.tx(readonly=True) as t:
        row = _load_cred(t, ctx)
    creds = _creds(ctx, row)
    adapter = get_adapter(row["provider_id"])
    secrets = secret_values(row, creds)
    if b.kind == "details":
        data = _provider_call(row, creds, adapter.describe_backend, creds, b.backend)
        kind = "discovery"
    else:
        data = _provider_call(row, creds, adapter.calibration, creds, b.backend)
        kind = "calibration"
    raw = data.pop("raw", None) if isinstance(data, dict) else None
    data = scrub(data, secrets)
    with ctx.tx() as t:
        sid = t.fetchval("""INSERT INTO provider_backend_snapshots (workspace_id, credential_id, provider_id, backend_id, kind,
                              data, raw, retrieved_by) VALUES ($1,$2,$3,$4,$5,$6,$7,$8) RETURNING id""",
                         row["workspace_id"], row["id"], row["provider_id"], b.backend, kind, Json(data),
                         Json(scrub(raw, secrets)) if raw is not None else None, ctx.user_id)
        audit(t, ctx, f"provider.{kind}_snapshot", target_type="provider_credential", target_id=row["id"],
              workspace_id=row["workspace_id"], details={"backend": b.backend, "snapshot_id": str(sid)})
    return {"snapshot_id": sid, "kind": kind, "data": data, "retrieved_at": dt.datetime.now(dt.timezone.utc)}


# ------------------------------------------------------------------ rate cards
class RateCardBody(BaseModel):
    provider_id: str = Field(min_length=1, max_length=64)
    backend_pattern: str = Field(default="*", min_length=1, max_length=500)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    per_task: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("1000000"))
    per_shot: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("10000"))
    per_second: Decimal = Field(default=Decimal(0), ge=0, le=Decimal("100000"))
    source_url: str = Field(min_length=8, max_length=1000)
    effective_from: dt.date
    note: str = Field(default="", max_length=2000)

    @field_validator("source_url")
    @classmethod
    def _https(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise ValueError("source_url must be an https:// link to the provider's published pricing")
        return v


@api("GET", "/api/v1/workspaces/{ws_id}/rate-cards")
def list_rate_cards(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        ws = require_workspace(t, ctx.user_id, ctx.uuid_param("ws_id"))
        rows = t.fetch("""SELECT rc.*, u.display_name AS created_by_name FROM provider_rate_cards rc
                          JOIN users u ON u.id = rc.created_by WHERE rc.workspace_id = $1 AND rc.archived_at IS NULL
                          ORDER BY rc.provider_id, rc.backend_pattern, rc.effective_from DESC""", ws["id"])
    return {"rate_cards": rows, "disclaimer": ESTIMATE_DISCLAIMER}


@api("POST", "/api/v1/workspaces/{ws_id}/rate-cards", body=RateCardBody)
def create_rate_card(ctx: Ctx):
    b: RateCardBody = ctx.body
    try:
        adapter = get_adapter(b.provider_id)
    except ProviderError as e:
        raise ApiError(422, "unsupported_provider", str(e))
    if not adapter.info.hardware:
        raise ApiError(422, "unsupported_provider", "Rate cards apply to external providers only")
    if b.per_task == 0 and b.per_shot == 0 and b.per_second == 0:
        raise ApiError(422, "empty_rate_card", "Enter at least one non-zero price component")
    with ctx.tx() as t:
        ws = require_workspace(t, ctx.user_id, ctx.uuid_param("ws_id"), "budget.manage")
        rid = t.fetchval("""INSERT INTO provider_rate_cards (workspace_id, provider_id, backend_pattern, currency, per_task,
                              per_shot, per_second, source_url, effective_from, note, created_by)
                            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) RETURNING id""",
                         ws["id"], b.provider_id, b.backend_pattern, b.currency, b.per_task, b.per_shot, b.per_second,
                         b.source_url, b.effective_from, b.note, ctx.user_id)
        audit(t, ctx, "rate_card.created", target_type="rate_card", target_id=rid, workspace_id=ws["id"],
              details={"provider": b.provider_id, "backend": b.backend_pattern, "currency": b.currency,
                       "per_task": str(b.per_task), "per_shot": str(b.per_shot), "per_second": str(b.per_second),
                       "source_url": b.source_url, "effective_from": str(b.effective_from)})
    return {"id": rid}


@api("DELETE", "/api/v1/rate-cards/{card_id}")
def archive_rate_card(ctx: Ctx):
    with ctx.tx() as t:
        rc = t.fetchone("SELECT * FROM provider_rate_cards WHERE id = $1 AND archived_at IS NULL", ctx.uuid_param("card_id"))
        if not rc:
            raise not_found("Rate card")
        require_workspace(t, ctx.user_id, rc["workspace_id"], "budget.manage")
        t.execute("UPDATE provider_rate_cards SET archived_at = now() WHERE id = $1", rc["id"])
        audit(t, ctx, "rate_card.archived", target_type="rate_card", target_id=rc["id"], workspace_id=rc["workspace_id"])
    return {"ok": True}


# --------------------------------------------------------------------- budgets
class BudgetBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    project_id: str | None = None
    amount_limit: Decimal = Field(ge=0, le=Decimal("100000000"))
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    period: Literal["month", "all_time"] = "month"
    hard_limit: bool = True
    allow_unestimated: bool = False


class BudgetPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    amount_limit: Decimal | None = Field(default=None, ge=0, le=Decimal("100000000"))
    hard_limit: bool | None = None
    allow_unestimated: bool | None = None


@api("GET", "/api/v1/workspaces/{ws_id}/budgets")
def list_budgets(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        ws = require_workspace(t, ctx.user_id, ctx.uuid_param("ws_id"))
        rows = t.fetch("""SELECT b.*, p.name AS project_name FROM budgets b LEFT JOIN projects p ON p.id = b.project_id
                          WHERE b.workspace_id = $1 AND b.archived_at IS NULL ORDER BY b.project_id NULLS FIRST, b.created_at""",
                       ws["id"])
        for r in rows:
            r["committed_estimate"] = committed_spend(t, r)
    return {"budgets": rows, "disclaimer": ESTIMATE_DISCLAIMER,
            "note": "Committed spend is the sum of Q-Studio estimates for hardware jobs that reached (or may reach) the "
                    "provider. It is not your provider invoice."}


@api("POST", "/api/v1/workspaces/{ws_id}/budgets", body=BudgetBody)
def create_budget(ctx: Ctx):
    b: BudgetBody = ctx.body
    with ctx.tx() as t:
        ws = require_workspace(t, ctx.user_id, ctx.uuid_param("ws_id"), "budget.manage")
        if b.project_id:
            p = t.fetchone("SELECT id, workspace_id FROM projects WHERE id = $1::uuid AND deleted_at IS NULL", b.project_id)
            if not p or p["workspace_id"] != ws["id"]:
                raise not_found("Project")
        bid = t.fetchval("""INSERT INTO budgets (workspace_id, project_id, name, amount_limit, currency, period, hard_limit,
                              allow_unestimated, created_by) VALUES ($1,$2::uuid,$3,$4,$5,$6,$7,$8,$9) RETURNING id""",
                         ws["id"], b.project_id, b.name, b.amount_limit, b.currency, b.period, b.hard_limit,
                         b.allow_unestimated, ctx.user_id)
        audit(t, ctx, "budget.created", target_type="budget", target_id=bid, workspace_id=ws["id"],
              details={**b.model_dump(mode="json")})
    return {"id": bid}


def _load_budget(t, ctx: Ctx) -> dict:
    b = t.fetchone("SELECT * FROM budgets WHERE id = $1 AND archived_at IS NULL", ctx.uuid_param("budget_id"))
    if not b:
        raise not_found("Budget")
    require_workspace(t, ctx.user_id, b["workspace_id"], "budget.manage")
    return b


@api("PATCH", "/api/v1/budgets/{budget_id}", body=BudgetPatch)
def update_budget(ctx: Ctx):
    changes = ctx.body.model_dump(exclude_unset=True, exclude_none=True)
    with ctx.tx() as t:
        b = _load_budget(t, ctx)
        for k, v in changes.items():  # keys are fixed by the BudgetPatch model
            t.execute(f"UPDATE budgets SET {k} = $2, updated_at = now() WHERE id = $1", b["id"], v)
        audit(t, ctx, "budget.updated", target_type="budget", target_id=b["id"], workspace_id=b["workspace_id"],
              details={k: str(v) for k, v in changes.items()})
    return {"ok": True}


@api("DELETE", "/api/v1/budgets/{budget_id}")
def archive_budget(ctx: Ctx):
    with ctx.tx() as t:
        b = _load_budget(t, ctx)
        t.execute("UPDATE budgets SET archived_at = now(), updated_at = now() WHERE id = $1", b["id"])
        audit(t, ctx, "budget.archived", target_type="budget", target_id=b["id"], workspace_id=b["workspace_id"])
    return {"ok": True}


# -------------------------------------------------------------------- estimates
class EstimateBody(BaseModel):
    provider_id: str
    backend: str = Field(min_length=1, max_length=500)
    shots: int = Field(ge=1, le=1_000_000)
    credential_id: str | None = None
    estimated_seconds: float | None = Field(default=None, ge=0, le=86400)


@api("POST", "/api/v1/projects/{project_id}/hardware/estimate", body=EstimateBody)
def hardware_estimate(ctx: Ctx):
    """Preflight for a hardware run: estimate, budget evaluation and backend snapshot freshness (no provider call)."""
    b: EstimateBody = ctx.body
    try:
        adapter = get_adapter(b.provider_id)
    except ProviderError as e:
        raise ApiError(422, "unsupported_provider", str(e))
    with ctx.tx(readonly=True) as t:
        p = require_project(t, ctx.user_id, ctx.uuid_param("project_id"))
        est = compute_estimate(t, p["workspace_id"], b.provider_id, b.backend, b.shots, estimated_seconds=b.estimated_seconds)
        budget = evaluate_budgets(t, p["workspace_id"], p["id"], est)
        snap = cal = None
        if b.credential_id:
            snap = t.fetchone("""SELECT * FROM provider_backend_snapshots WHERE credential_id = $1::uuid AND backend_id = $2
                                 AND kind = 'discovery' ORDER BY retrieved_at DESC LIMIT 1""", b.credential_id, b.backend)
            cal = t.fetchone("""SELECT * FROM provider_backend_snapshots WHERE credential_id = $1::uuid AND backend_id = $2
                                AND kind = 'calibration' ORDER BY retrieved_at DESC LIMIT 1""", b.credential_id, b.backend)
    return {"estimate": jsonable(est), "budget": budget, "backend_snapshot": _snapshot_out(snap),
            "calibration_snapshot": _snapshot_out(cal), "provider": {"id": adapter.info.id, "name": adapter.info.name,
                                                                   "support": adapter.info.support,
                                                                   "verified_live": adapter.info.verified_live},
            "can_submit": "job.hardware" in p["my_permissions"]}
