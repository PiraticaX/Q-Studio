"""Knowledge Copilot API — fully local (no external AI, embeddings or search services).

Routes accept only structured context references (UUIDs, a diagnostic id, a gate index); never
file paths, URLs, SQL or object-store keys.  The free-text ``query`` is used for deterministic
intent matching and full-text search and is never logged or stored.
"""
from __future__ import annotations

import datetime as dt
import re
import time
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..http import ApiError, Ctx, api, forbidden, not_found
from ..knowledge import compose
from ..knowledge.content import CATEGORIES
from ..knowledge.intents import INTENTS
from ..knowledge.search import article as get_article
from ..knowledge.search import search as kb_search
from ..services.access import require_workspace
from ..services.events import audit

UUID_RE = r"^[0-9a-fA-F-]{36}$"
LOCAL_NOTICE = ("No external AI provider is connected. Knowledge Copilot uses verified Q-Studio documentation and "
                "authorised product data only.")


def _is_admin(ctx: Ctx) -> bool:
    return bool(ctx.user and ctx.user.get("is_platform_admin"))


def _record_usage(ctx: Ctx, intent: str, context_type: str, matched: bool, started: float) -> None:
    """Aggregate, identifier-free usage counters (never the query text)."""
    try:
        with ctx.db.tx() as t:
            t.execute("""INSERT INTO knowledge_usage_daily (day, intent, context_type, matched, requests, latency_ms)
                         VALUES (current_date, $1, $2, $3, 1, $4)
                         ON CONFLICT (day, intent, context_type, matched)
                         DO UPDATE SET requests = knowledge_usage_daily.requests + 1,
                                       latency_ms = knowledge_usage_daily.latency_ms + EXCLUDED.latency_ms""",
                      intent, context_type, matched, int((time.perf_counter() - started) * 1000))
    except Exception:  # noqa: BLE001 - metrics must never break an answer
        pass


@api("GET", "/api/v1/knowledge-copilot/status")
def kc_status(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        docs = t.fetchval("SELECT count(*) FROM knowledge_documents WHERE active")
        run = t.fetchone("""SELECT finished_at, outcome, documents FROM knowledge_index_runs
                            WHERE outcome IN ('succeeded','unchanged') ORDER BY id DESC LIMIT 1""")
        legacy = t.fetchval("SELECT count(*) FROM copilot_messages WHERE user_id = $1", ctx.user_id)
    return {"mode": "local_knowledge", "external_provider": None, "status_label": "Local knowledge only",
            "notice": LOCAL_NOTICE, "articles": docs, "last_indexed": run, "intents": [i for i in INTENTS if i != "UNKNOWN"],
            "legacy_conversations": legacy, "is_admin": _is_admin(ctx)}


@api("GET", "/api/v1/knowledge-copilot/categories")
def kc_categories(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        rows = t.fetch("""SELECT category, count(*) AS articles FROM knowledge_documents WHERE active
                          AND visibility = 'authenticated' GROUP BY category ORDER BY category""")
    return {"categories": rows}


@api("GET", "/api/v1/knowledge-copilot/search")
def kc_search(ctx: Ctx):
    started = time.perf_counter()
    cat = ctx.query.get("category") or None
    if cat and cat not in CATEGORIES:
        raise ApiError(422, "invalid_category", f"category must be one of {', '.join(CATEGORIES)}")
    src = ctx.query.get("source") or None
    if src and not re.match(r"^knowledge/[a-z]+/?$", src):
        raise ApiError(422, "invalid_source", "source must be a knowledge/<category> prefix")
    with ctx.tx(readonly=True) as t:
        res = kb_search(t, ctx.query.get("q"), categories=[cat] if cat else None, source=src,
                        limit=ctx.q_int("limit", 10, hi=50), offset=ctx.q_int("offset", 0, lo=0, hi=1000), admin=_is_admin(ctx))
    _record_usage(ctx, "FIND_DOCUMENTATION", "none", bool(res["total"]), started)
    return {**res, "highlight_markers": ["⟦", "⟧"]}


@api("GET", "/api/v1/knowledge-copilot/articles/{slug}")
def kc_article(ctx: Ctx):
    with ctx.tx(readonly=True) as t:
        a = get_article(t, ctx.params.get("slug", ""), admin=_is_admin(ctx))
    if not a:
        raise not_found("Article")
    return {"article": a}


class ResolveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal[INTENTS] | None = None  # type: ignore[valid-type]
    query: str | None = Field(default=None, max_length=300)
    project_id: str | None = Field(default=None, pattern=UUID_RE)
    circuit_id: str | None = Field(default=None, pattern=UUID_RE)
    job_id: str | None = Field(default=None, pattern=UUID_RE)
    job_ids: list[str] = Field(default_factory=list, max_length=6)
    experiment_id: str | None = Field(default=None, pattern=UUID_RE)
    file_id: str | None = Field(default=None, pattern=UUID_RE)
    diagnostic_id: str | None = Field(default=None, pattern=r"^[uwgv]\d{1,4}$")
    selected_gate_index: int | None = Field(default=None, ge=0, le=100000)
    provider_id: str | None = Field(default=None, pattern=r"^[a-z_]{2,40}$")
    backend: str | None = Field(default=None, max_length=300, pattern=r"^[A-Za-z0-9_:/.\-]+$")
    credential_id: str | None = Field(default=None, pattern=UUID_RE)
    shots: int | None = Field(default=None, ge=1, le=1_000_000)


@api("POST", "/api/v1/knowledge-copilot/resolve", body=ResolveBody)
def kc_resolve(ctx: Ctx):
    started = time.perf_counter()
    b = ctx.body.model_dump()
    for j in b["job_ids"]:
        if not re.match(UUID_RE, j):
            raise ApiError(422, "validation_error", "job_ids must be UUIDs")
    ctype = next((k for k in ("circuit_id", "job_id", "file_id", "experiment_id") if b.get(k)), None)
    ctype = (ctype or ("job_ids" if b["job_ids"] else "none")).replace("_id", "").replace("_ids", "s")
    try:
        with ctx.tx(readonly=True) as t:
            out = compose.resolve(t, ctx.user_id, b, admin=_is_admin(ctx))
    except ApiError as e:
        if e.status in (403, 404):
            with ctx.tx() as t:
                audit(t, ctx, "knowledge_copilot.context_denied", target_type=ctype, outcome="denied",
                      details={"intent": b.get("intent"), "status": e.status})
        _record_usage(ctx, b.get("intent") or "UNKNOWN", ctype, False, started)
        raise
    _record_usage(ctx, out["intent"], ctype, out["confidence"] in ("verified", "partial"), started)
    out["notice"] = LOCAL_NOTICE
    return {"response": out}


class FeedbackBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    response_kind: Literal[INTENTS]  # type: ignore[valid-type]
    helpful: bool
    document_slug: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,118}$")
    category: Literal["incorrect", "incomplete", "not_relevant", "hard_to_read", "other"] | None = None
    workspace_id: str | None = Field(default=None, pattern=UUID_RE)


@api("POST", "/api/v1/knowledge-copilot/feedback", body=FeedbackBody)
def kc_feedback(ctx: Ctx):
    b: FeedbackBody = ctx.body
    with ctx.tx() as t:
        if b.workspace_id:
            require_workspace(t, ctx.user_id, uuid.UUID(b.workspace_id))
        t.execute("""INSERT INTO knowledge_copilot_feedback (user_id, workspace_id, response_kind, document_slug, helpful, category)
                     VALUES ($1,$2::uuid,$3,$4,$5,$6)""", ctx.user_id, b.workspace_id, b.response_kind, b.document_slug,
                  b.helpful, b.category)
        audit(t, ctx, "knowledge_copilot.feedback", target_type="knowledge_article", target_id=b.document_slug,
              details={"intent": b.response_kind, "helpful": b.helpful, "category": b.category})
    return {"ok": True}


@api("POST", "/api/v1/knowledge-copilot/reindex")
def kc_reindex(ctx: Ctx):
    if not _is_admin(ctx):
        with ctx.tx() as t:
            audit(t, ctx, "knowledge_copilot.reindex", outcome="denied")
        raise forbidden("Only platform administrators can re-index knowledge content "
                        "(developers can run `python -m qstudio_api.knowledge`)")
    from ..knowledge.content import load
    from ..knowledge.index import sync
    compose._bundle.cache_clear()
    report = sync(ctx.db, "admin", load(), force=ctx.query.get("force") == "1")
    with ctx.tx() as t:
        audit(t, ctx, "knowledge_copilot.reindex", details={k: report[k] for k in ("outcome", "inserted", "updated",
                                                                                     "deactivated", "articles")})
    return {"report": report}


@api("GET", "/api/v1/knowledge-copilot/health")
def kc_health(ctx: Ctx):
    if not _is_admin(ctx):
        raise forbidden("Only platform administrators can view knowledge health")
    stale_before = dt.date.today() - dt.timedelta(days=365)
    with ctx.tx(readonly=True) as t:
        counts = t.fetch("""SELECT category, count(*) FILTER (WHERE active) AS active, count(*) FILTER (WHERE NOT active) AS inactive
                            FROM knowledge_documents GROUP BY category ORDER BY category""")
        stale = t.fetch("""SELECT slug, title, content_updated, status FROM knowledge_documents WHERE active
                           AND (content_updated < $1 OR status <> 'verified') ORDER BY content_updated""", stale_before)
        unmatched = t.fetch("""SELECT intent, context_type, sum(requests) AS requests FROM knowledge_usage_daily
                               WHERE NOT matched AND day >= current_date - 30 GROUP BY intent, context_type
                               ORDER BY requests DESC LIMIT 20""")
        usage = t.fetch("""SELECT intent, sum(requests) AS requests, round(sum(latency_ms)::numeric / greatest(sum(requests), 1), 1)
                           AS avg_latency_ms FROM knowledge_usage_daily WHERE day >= current_date - 30
                           GROUP BY intent ORDER BY requests DESC""")
        helpful = t.fetch("SELECT * FROM app_knowledge_feedback_summary() ORDER BY helpful DESC LIMIT 20")
        runs = t.fetch("""SELECT id, started_at, finished_at, trigger_kind, outcome, documents, inserted, updated, deactivated,
                                 errors FROM knowledge_index_runs ORDER BY id DESC LIMIT 10""")
    return {"categories": counts, "stale_or_unverified": stale, "unmatched_last_30_days": unmatched,
            "usage_last_30_days": usage, "feedback": helpful, "index_runs": runs}
