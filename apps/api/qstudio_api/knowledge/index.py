"""Index version-controlled knowledge into PostgreSQL (full-text search, no embeddings).

``sync()`` is idempotent: unchanged articles are left alone, changed ones are
updated, removed ones are *deactivated* (never deleted), and mappings are
upserted the same way.  A transaction-scoped advisory lock serialises
concurrent runs (several API processes starting at once).
"""
from __future__ import annotations

import json
from typing import Any

from ..db import Database, Json
from .content import Bundle, load, mapping_hash

LOCK_KEY = 0x51_4B_43_01  # "QKC" + 1

# Weighted search document: title (A), aliases/tags/keywords (A), summary (B), body (C).
_VECTOR = """setweight(to_tsvector('english', $2), 'A')
             || setweight(to_tsvector('english', array_to_string($6::text[] || $7::text[] || $8::text[], ' ')), 'A')
             || setweight(to_tsvector('english', $4), 'B')
             || setweight(to_tsvector('english', $5), 'C')"""


def sync(db: Database, trigger: str = "cli", bundle: Bundle | None = None, force: bool = False) -> dict[str, Any]:
    b = bundle or load()
    report = b.report()
    if not b.articles and not b.errors:
        report["errors"] = ["Knowledge bundle contains no articles"]
    if report["errors"]:
        return {**report, "outcome": "failed", "inserted": 0, "updated": 0, "deactivated": 0}
    with db.tx() as t:
        t.execute("SELECT pg_advisory_xact_lock($1)", LOCK_KEY)
        last = t.fetchone("""SELECT bundle_hash FROM knowledge_index_runs WHERE outcome IN ('succeeded','unchanged')
                             ORDER BY id DESC LIMIT 1""")
        if not force and last and last["bundle_hash"] == b.bundle_hash and not b.errors:
            if trigger != "startup":
                t.execute("""INSERT INTO knowledge_index_runs (trigger_kind, outcome, documents, bundle_hash, finished_at)
                             VALUES ($1,'unchanged',$2,$3,now())""", trigger, len(b.articles), b.bundle_hash)
            return {**report, "outcome": "unchanged", "inserted": 0, "updated": 0, "deactivated": 0}
        run_id = t.fetchval("""INSERT INTO knowledge_index_runs (trigger_kind, bundle_hash) VALUES ($1,$2) RETURNING id""",
                            trigger, b.bundle_hash)
        existing = {r["slug"]: r for r in t.fetch("SELECT id, slug, content_hash, active FROM knowledge_documents")}
        inserted = updated = deactivated = 0
        for a in b.articles:
            prev = existing.get(a.slug)
            if prev and prev["content_hash"] == a.content_hash and prev["active"]:
                continue
            args = (a.slug, a.title, a.category, a.summary, a.body, a.tags, a.aliases, a.keywords, a.related,
                    a.source_path, a.product_version, a.status, a.visibility, a.content_hash, a.updated)
            if prev:
                t.execute(f"""UPDATE knowledge_documents SET title = $2, category = $3, summary = $4, body = $5, tags = $6,
                                aliases = $7, keywords = $8, related_slugs = $9, source_path = $10, product_version = $11,
                                status = $12, visibility = $13, content_hash = $14, content_updated = $15::date,
                                search_vector = {_VECTOR}, active = true, deactivated_at = NULL, updated_at = now()
                              WHERE slug = $1""", *args)
                updated += 1
            else:
                t.execute(f"""INSERT INTO knowledge_documents (slug, title, category, summary, body, tags, aliases, keywords,
                                related_slugs, source_path, product_version, status, visibility, content_hash,
                                content_updated, search_vector)
                              VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15::date,{_VECTOR})""", *args)
                inserted += 1
        live = {a.slug for a in b.articles}
        for slug, row in existing.items():
            if slug not in live and row["active"]:
                t.execute("UPDATE knowledge_documents SET active = false, deactivated_at = now() WHERE id = $1", row["id"])
                deactivated += 1
        # relationships (rebuilt from related_slugs of active articles)
        t.execute("DELETE FROM knowledge_document_links")
        t.execute("""INSERT INTO knowledge_document_links (document_id, related_document_id)
                     SELECT d.id, r.id FROM knowledge_documents d
                     JOIN knowledge_documents r ON r.slug = ANY (d.related_slugs) AND r.active
                     WHERE d.active AND r.id <> d.id ON CONFLICT DO NOTHING""")
        # mappings
        live_diag = set()
        for d in b.diagnostics:
            fw = d.get("match", {}).get("framework") or "*"
            live_diag.add((d["code"], fw))
            t.execute("""INSERT INTO knowledge_diagnostic_mappings (diagnostic_code, framework, document_slug, title,
                           explanation_template, convertible, runnable, supported_actions, alternatives, content_hash)
                         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
                         ON CONFLICT (diagnostic_code, framework) DO UPDATE SET document_slug = EXCLUDED.document_slug,
                           title = EXCLUDED.title, explanation_template = EXCLUDED.explanation_template,
                           convertible = EXCLUDED.convertible, runnable = EXCLUDED.runnable,
                           supported_actions = EXCLUDED.supported_actions, alternatives = EXCLUDED.alternatives,
                           content_hash = EXCLUDED.content_hash, active = true, updated_at = now()""",
                      d["code"], fw, d["document_slug"], d["title"], d["explanation"], d["convertible"], d["runnable"],
                      Json(d.get("supported_actions", [])), Json(d.get("alternatives", [])), mapping_hash(d))
        for r in t.fetch("SELECT diagnostic_code, framework FROM knowledge_diagnostic_mappings WHERE active"):
            if (r["diagnostic_code"], r["framework"]) not in live_diag:
                t.execute("""UPDATE knowledge_diagnostic_mappings SET active = false, updated_at = now()
                             WHERE diagnostic_code = $1 AND framework = $2""", r["diagnostic_code"], r["framework"])
        live_err = set()
        for j in b.job_errors:
            live_err.add(j["error_code"])
            t.execute("""INSERT INTO knowledge_job_error_mappings (error_code, document_slug, title, explanation_template,
                           retry_policy, may_incur_provider_charge, not_verified, supported_actions, content_hash)
                         VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)
                         ON CONFLICT (error_code) DO UPDATE SET document_slug = EXCLUDED.document_slug, title = EXCLUDED.title,
                           explanation_template = EXCLUDED.explanation_template, retry_policy = EXCLUDED.retry_policy,
                           may_incur_provider_charge = EXCLUDED.may_incur_provider_charge,
                           not_verified = EXCLUDED.not_verified, supported_actions = EXCLUDED.supported_actions,
                           content_hash = EXCLUDED.content_hash, active = true, updated_at = now()""",
                      j["error_code"], j["document_slug"], j["title"], j["explanation"], j["retry_policy"],
                      j["may_incur_provider_charge"], j.get("not_verified", ""), Json(j.get("supported_actions", [])),
                      mapping_hash(j))
        for r in t.fetch("SELECT error_code FROM knowledge_job_error_mappings WHERE active"):
            if r["error_code"] not in live_err:
                t.execute("UPDATE knowledge_job_error_mappings SET active = false, updated_at = now() WHERE error_code = $1",
                          r["error_code"])
        outcome = "succeeded"
        t.execute("""UPDATE knowledge_index_runs SET finished_at = now(), outcome = $2, documents = $3, inserted = $4,
                     updated = $5, deactivated = $6, errors = $7 WHERE id = $1""",
                  run_id, outcome, len(b.articles), inserted, updated, deactivated, Json(b.errors))
    return {**report, "outcome": outcome, "inserted": inserted, "updated": updated, "deactivated": deactivated}


def main() -> None:  # python -m qstudio_api.knowledge [--check] [--force]
    import argparse
    import os
    import sys
    ap = argparse.ArgumentParser(description="Validate and index Q-Studio knowledge content (no network access).")
    ap.add_argument("--check", action="store_true", help="validate only; do not touch the database")
    ap.add_argument("--force", action="store_true", help="re-index even if content is unchanged")
    args = ap.parse_args()
    b = load()
    if args.check:
        print(json.dumps(b.report(), indent=2))
        sys.exit(1 if b.errors else 0)
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        sys.exit("DATABASE_URL is required (or use --check)")
    db = Database(dsn, max_connections=1, application_name="qstudio-knowledge")
    try:
        result = sync(db, "cli", b, force=args.force)
        print(json.dumps(result, indent=2))
    finally:
        db.close()
    sys.exit(1 if result["outcome"] == "failed" else 0)
