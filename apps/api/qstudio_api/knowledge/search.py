"""Deterministic documentation search with PostgreSQL full-text search.

Ranking = ts_rank_cd over the weighted search vector (title/aliases/tags/keywords
A, summary B, body C) plus fixed boosts: exact alias or slug (+5), exact
keyword/error-code token (+2), title containing the phrase (+2).  If the
web-search style query (``websearch_to_tsquery``: quoted phrases, ``OR``, ``-``)
matches nothing, a prefix OR-query over sanitised tokens is tried and the
result is flagged ``fallback``.  Highlights use ⟦ ⟧ markers in plain text (the
client renders them; no HTML is produced).
"""
from __future__ import annotations

import re
from typing import Any

from ..db import Tx
from .intents import normalise

HL_START, HL_STOP = "⟦", "⟧"
_HEADLINE = f"StartSel={HL_START}, StopSel={HL_STOP}, MaxFragments=2, MaxWords=24, MinWords=8, FragmentDelimiter= … "


def _tokens(q: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9_]+", q.lower()) if len(t) > 1][:12]


def search(t: Tx, query: str | None, *, categories: tuple[str, ...] | list[str] | None = None,
           source: str | None = None, limit: int = 10, offset: int = 0, admin: bool = False) -> dict[str, Any]:
    q = normalise(query)
    limit = max(1, min(int(limit), 50))
    offset = max(0, min(int(offset), 1000))
    cats = list(categories) if categories else None
    vis = ["authenticated", "admin"] if admin else ["authenticated"]
    base = """FROM knowledge_documents d WHERE d.active AND d.status <> 'draft' AND d.visibility = ANY($1::text[])
              AND ($2::text[] IS NULL OR d.category = ANY($2::text[]))
              AND ($3::text IS NULL OR d.source_path LIKE $3::text || '%')"""
    if not q:
        total = t.fetchval(f"SELECT count(*) {base}", vis, cats, source)
        rows = t.fetch(f"""SELECT d.slug, d.title, d.category, d.summary, d.tags, d.source_path, d.product_version,
                                  d.content_updated, d.related_slugs, NULL::text AS highlight, 0::float AS score
                           {base} ORDER BY d.category, d.title LIMIT $4 OFFSET $5""", vis, cats, source, limit, offset)
        return {"query": q, "total": total, "results": rows, "fallback": False, "limit": limit, "offset": offset}
    toks = _tokens(q)
    ql = q.lower()

    def run(tsq_sql: str, arg: str, min_tokens: int = 0) -> tuple[int, list[dict]]:
        # $1 visibility, $2 categories, $3 source prefix, $4 tsquery text, $5 lowered query, $6 tokens, $7 limit, $8 offset
        score = f"""ts_rank_cd(d.search_vector, {tsq_sql}, 32)
                    + CASE WHEN $5 = ANY(d.aliases) OR d.slug = $5 THEN 5 ELSE 0 END
                    + CASE WHEN d.keywords && $6::text[] THEN 2 ELSE 0 END
                    + CASE WHEN position($5 in lower(d.title)) > 0 THEN 2 ELSE 0 END"""
        where = f"{base} AND (d.search_vector @@ {tsq_sql} OR $5 = ANY(d.aliases) OR d.keywords && $6::text[])"
        if min_tokens:
            # partial matches must contain at least half of the meaningful query words
            where += f""" AND ($5 = ANY(d.aliases) OR d.keywords && $6::text[] OR
                         (SELECT count(*) FROM unnest($6::text[]) tk
                          WHERE numnode(to_tsquery('english', tk || ':*')) > 0
                            AND d.search_vector @@ to_tsquery('english', tk || ':*')) >= {int(min_tokens)})"""
        total = t.fetchval(f"SELECT count(*) {where}", vis, cats, source, arg, ql, toks)
        rows = t.fetch(f"""SELECT d.slug, d.title, d.category, d.summary, d.tags, d.source_path, d.product_version,
                                  d.content_updated, d.related_slugs,
                                  ts_headline('english', d.summary || ' ' || d.body, {tsq_sql}, '{_HEADLINE}') AS highlight,
                                  ({score})::float AS score
                           {where} ORDER BY score DESC, d.title LIMIT $7 OFFSET $8""",
                       vis, cats, source, arg, ql, toks, limit, offset)
        return total, rows

    total, rows = run("websearch_to_tsquery('english', $4)", q)
    fallback = False
    if not total and toks:
        prefix = " | ".join(f"{tok}:*" for tok in toks)   # tokens are [a-z0-9_] only: safe for to_tsquery
        content = t.fetchval("""SELECT count(*) FROM unnest($1::text[]) tk
                                WHERE numnode(to_tsquery('english', tk || ':*')) > 0""", toks) or 0
        total, rows = run("to_tsquery('english', $4)", prefix, max(1, -(-int(content) // 2)))
        fallback = bool(total)
    for r in rows:
        r["score"] = round(r["score"], 4)
    return {"query": q, "total": total, "results": rows, "fallback": fallback, "limit": limit, "offset": offset}


def article(t: Tx, slug: str, admin: bool = False) -> dict | None:
    if not re.match(r"^[a-z0-9][a-z0-9-]{0,118}$", slug or ""):
        return None
    vis = ["authenticated", "admin"] if admin else ["authenticated"]
    a = t.fetchone("""SELECT slug, title, category, summary, body, tags, aliases, source_path, product_version, status,
                             content_updated, content_hash, updated_at, active FROM knowledge_documents
                      WHERE slug = $1 AND visibility = ANY($2::text[]) AND active""", slug, vis)
    if not a:
        return None
    a["related"] = t.fetch("""SELECT r.slug, r.title, r.summary, r.category FROM knowledge_document_links l
                              JOIN knowledge_documents d ON d.id = l.document_id
                              JOIN knowledge_documents r ON r.id = l.related_document_id
                              WHERE d.slug = $1 AND r.active ORDER BY r.title""", slug)
    return a


def brief(t: Tx, slugs: list[str]) -> list[dict]:
    if not slugs:
        return []
    rows = t.fetch("""SELECT slug, title, summary, category FROM knowledge_documents
                      WHERE slug = ANY($1::text[]) AND active AND visibility = 'authenticated'""", list(dict.fromkeys(slugs)))
    order = {s: i for i, s in enumerate(dict.fromkeys(slugs))}
    return sorted(rows, key=lambda r: order.get(r["slug"], 999))
