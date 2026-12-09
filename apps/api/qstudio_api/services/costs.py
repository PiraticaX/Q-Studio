"""Hardware cost estimates and budget enforcement.

Q-Studio is not the hardware billing authority: providers bill customers
directly.  Estimates here are advisory and come from exactly one of:

* ``provider_reported`` – a figure returned by the provider adapter itself;
* ``rate_card``         – a price list a workspace administrator entered from the
                          provider's published pricing, with source URL and
                          effective date;
* ``unavailable``       – neither exists, so no number is shown.

Budgets are enforced server-side before a hardware job is queued, against the
sum of estimates of jobs that reached (or may reach) the provider.  Budget rows
are locked ``FOR UPDATE`` during the check so concurrent submissions cannot
both slip under the limit.
"""
from __future__ import annotations

import datetime as dt
import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ..db import Json, Tx

ESTIMATE_DISCLAIMER = ("Estimate only. Your hardware provider bills you directly under your own account; "
                       "actual charges may differ (queue, retries, minimums, taxes and discounts are not modelled).")


def _q(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def find_rate_card(t: Tx, workspace_id: uuid.UUID, provider_id: str, backend: str) -> dict | None:
    return t.fetchone("""SELECT * FROM provider_rate_cards
                         WHERE workspace_id = $1 AND provider_id = $2 AND archived_at IS NULL
                           AND (backend_pattern = $3 OR backend_pattern = '*') AND effective_from <= current_date
                         ORDER BY (backend_pattern = $3) DESC, effective_from DESC, created_at DESC LIMIT 1""",
                      workspace_id, provider_id, backend)


def compute_estimate(t: Tx, workspace_id: uuid.UUID, provider_id: str, backend: str, shots: int,
                     provider_reported: dict | None = None, estimated_seconds: float | None = None) -> dict[str, Any]:
    """Return an (unsaved) estimate dict. Never invents a price."""
    base = {"provider_id": provider_id, "backend": backend, "shots": shots, "disclaimer": ESTIMATE_DISCLAIMER}
    if provider_reported and provider_reported.get("amount") is not None and provider_reported.get("currency"):
        return {**base, "basis": "provider_reported", "amount": _q(Decimal(str(provider_reported["amount"]))),
                "currency": provider_reported["currency"], "rate_card_id": None,
                "details": {"provider": provider_reported}}
    card = find_rate_card(t, workspace_id, provider_id, backend)
    if not card:
        return {**base, "basis": "unavailable", "amount": None, "currency": None, "rate_card_id": None,
                "details": {"reason": "No provider estimate is available and no rate card is configured for this "
                                      "provider/backend.", "next_action": "A workspace admin can add a rate card from "
                                      "the provider's published pricing in Hardware → Rate cards."}}
    per_task, per_shot, per_second = Decimal(card["per_task"]), Decimal(card["per_shot"]), Decimal(card["per_second"])
    components = {"per_task": str(per_task), "per_shot": str(per_shot), "shots": shots}
    if per_second > 0:
        if estimated_seconds is None:
            return {**base, "basis": "unavailable", "amount": None, "currency": card["currency"], "rate_card_id": card["id"],
                    "details": {"reason": "This rate card charges by execution time, which Q-Studio cannot predict.",
                                "next_action": "Provide an expected execution time to compute an estimate.",
                                "rate_card": _card_ref(card)}}
        components.update(per_second=str(per_second), estimated_seconds=estimated_seconds)
    amount = per_task + per_shot * shots + per_second * Decimal(str(estimated_seconds or 0))
    return {**base, "basis": "rate_card", "amount": _q(amount), "currency": card["currency"], "rate_card_id": card["id"],
            "details": {"components": components, "rate_card": _card_ref(card)}}


def _card_ref(card: dict) -> dict:
    return {"id": str(card["id"]), "source_url": card["source_url"], "effective_from": str(card["effective_from"]),
            "backend_pattern": card["backend_pattern"], "note": card["note"]}


def save_estimate(t: Tx, est: dict, workspace_id: uuid.UUID, project_id: uuid.UUID | None, job_id: Any,
                  user_id: uuid.UUID | None) -> uuid.UUID:
    return t.fetchval("""INSERT INTO cost_estimates (workspace_id, project_id, job_id, provider_id, backend, shots, basis,
                           amount, currency, rate_card_id, details, created_by)
                         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12) RETURNING id""",
                      workspace_id, project_id, job_id, est["provider_id"], est["backend"], est["shots"], est["basis"],
                      est["amount"], est["currency"], est["rate_card_id"], Json(est["details"]), user_id)


def _period_start(period: str) -> dt.datetime | None:
    if period == "all_time":
        return None
    now = dt.datetime.now(dt.timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def committed_spend(t: Tx, budget: dict) -> Decimal:
    """Sum of estimates for hardware jobs in scope that reached, or may still reach, the provider.

    Jobs that ended before submission (cancelled, rejected, failed with no provider job id) are excluded.
    Estimates in another currency are not converted and not counted (they are reported separately).
    """
    start = _period_start(budget["period"])
    v = t.fetchval("""SELECT coalesce(sum(ce.amount), 0) FROM cost_estimates ce JOIN execution_jobs j ON j.id = ce.job_id
                      WHERE j.workspace_id = $1 AND ($2::uuid IS NULL OR j.project_id = $2)
                        AND ce.amount IS NOT NULL AND ce.currency = $3
                        AND ($4::timestamptz IS NULL OR j.created_at >= $4)
                        AND (j.provider_job_id IS NOT NULL OR j.submission_started_at IS NOT NULL
                             OR j.status IN ('queued','provisioning','compiling','submitted','running','collecting'))""",
                   budget["workspace_id"], budget["project_id"], budget["currency"], start)
    return Decimal(v or 0)


def applicable_budgets(t: Tx, workspace_id: uuid.UUID, project_id: uuid.UUID, lock: bool = False) -> list[dict]:
    return t.fetch(f"""SELECT * FROM budgets WHERE workspace_id = $1 AND archived_at IS NULL
                         AND (project_id IS NULL OR project_id = $2) ORDER BY project_id NULLS FIRST, created_at
                         {'FOR UPDATE' if lock else ''}""", workspace_id, project_id)


def evaluate_budgets(t: Tx, workspace_id: uuid.UUID, project_id: uuid.UUID, est: dict, lock: bool = False) -> dict:
    """Return {"allowed": bool, "blocking": [...], "warnings": [...], "budgets": [...]}."""
    out = {"allowed": True, "blocking": [], "warnings": [], "budgets": []}
    for b in applicable_budgets(t, workspace_id, project_id, lock):
        spent = committed_spend(t, b)
        limit = Decimal(b["amount_limit"])
        entry = {"id": str(b["id"]), "name": b["name"], "scope": "project" if b["project_id"] else "workspace",
                 "limit": str(limit), "currency": b["currency"], "period": b["period"], "hard_limit": b["hard_limit"],
                 "committed_estimate": str(_q(spent))}
        problem = None
        if est["amount"] is None:
            if not b["allow_unestimated"]:
                problem = ("budget_estimate_unavailable",
                           f"Budget “{b['name']}” requires a cost estimate, and none is available for this backend.")
        elif est["currency"] != b["currency"]:
            if not b["allow_unestimated"]:
                problem = ("budget_currency_mismatch",
                           f"Budget “{b['name']}” is in {b['currency']} but the estimate is in {est['currency']}; "
                           "Q-Studio does not convert currencies.")
        else:
            after = spent + Decimal(est["amount"])
            entry["after_submission"] = str(_q(after))
            if after > limit:
                problem = ("budget_exceeded",
                           f"Budget “{b['name']}” would be exceeded: {_q(after)} of {limit} {b['currency']} "
                           f"({b['period'].replace('_', ' ')}).")
        if problem:
            entry["problem"] = {"code": problem[0], "message": problem[1]}
            (out["blocking"] if b["hard_limit"] else out["warnings"]).append(entry)
        out["budgets"].append(entry)
    out["allowed"] = not out["blocking"]
    return out


def jsonable(est: dict) -> dict:
    return {**est, "amount": str(est["amount"]) if est.get("amount") is not None else None,
            "rate_card_id": str(est["rate_card_id"]) if est.get("rate_card_id") else None}
