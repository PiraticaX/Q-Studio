# Authoring Knowledge Copilot content

All Knowledge Copilot content lives in the repository under `knowledge/` and is reviewed like code.
The database index is derived from it and can be rebuilt at any time.

```
knowledge/
  product/  concepts/  gates/  diagnostics/  jobs/  algorithms/  providers/  glossary/   (exports/, templates/ allowed)
  mappings/diagnostics.json   static-analysis diagnostic catalogue (ordered)
  mappings/job_errors.json    job error-code catalogue
```

Only these locations are read. Symlinks, hidden files, files over 200 KB and non-UTF-8 files are
rejected; nothing else on disk (`.env`, project files, `node_modules`, build output) is ever indexed.

## Article format

```markdown
---
slug: export-formats
title: Export formats
category: product
summary: One sentence shown in search results.
tags: export
aliases: export help, download results
keywords: csv, json, pdf
related: project-import-export, reports
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Markdown body (headings, paragraphs, lists, tables, `code`, **bold**).
```

Rules (enforced by the loader and `tests/knowledge`):

* `slug` = file name, lowercase letters, digits and hyphens; unique across all categories.
* `category` = directory name. `status`: `verified`, `draft` (not searchable) or `deprecated`.
  `visibility`: `authenticated` or `admin`.
* No `<script>`, `<iframe>`, `<object>`, `<embed>`, `<style>` or `javascript:`.
* `related` slugs must exist (reported as warnings).
* Document only what exists in this build. Mark providers as supported, partially supported,
  planned, unsupported or unverified exactly as `BUILD_STATUS.md` states.

## Diagnostic mappings

`mappings/diagnostics.json` is an **ordered** list; the first entry whose `match` fits wins:

```json
{"code": "unbound_parameter", "title": "Unbound symbolic parameter",
 "match": {"kind": "warning", "pattern": "need values before execution|^Unbound parameter"},
 "explanation": "…", "convertible": "yes", "runnable": "After binding values.",
 "alternatives": ["…"], "aliases": ["…"], "keywords": ["…"], "document_slug": "diagnostic-unbound-parameter"}
```

`kind` is `unsupported` (a construct the converter skipped), `warning` (conversion or validation
warning) or `generator_warning` (code export). `pattern` is a regular expression over the message the
analyser actually emits; `framework` optionally restricts the entry. Do not invent diagnostics: add an
entry only for a message the code produces, and add a test in `tests/knowledge/test_knowledge_unit.py`.
Each code needs an article `diagnostics/diagnostic-<code-with-hyphens>.md`.

## Job error mappings

```json
{"error_code": "worker_lost", "document_slug": "worker-lost", "title": "…", "explanation": "…",
 "retry_policy": "safe_rerun", "may_incur_provider_charge": "no",
 "not_verified": "What Q-Studio cannot know", "supported_actions": ["open_job"]}
```

`retry_policy`: `safe_rerun`, `fix_then_rerun`, `check_provider_first`, `retry_collection_only`,
`not_applicable`, `contact_admin`. `may_incur_provider_charge`: `no`, `only_if_resubmitted`,
`already_possible` (local runs are always reported as no charge). Every error code the worker or API
writes must have an entry; `tests/knowledge` checks the worker's codes.

## Gates, templates and providers

* **Gates:** add or update an article in `gates/` and map the gate name in
  `GATE_ARTICLE` (`apps/api/qstudio_api/knowledge/compose.py`). Only gates in the gate registry
  (`qstudio_quantum/gates.py`) may be documented; the unit tests check the mapping is complete.
* **Algorithm templates:** one article per entry of the Algorithm library
  (`algorithm-<id-with-hyphens>.md`); the tests require an exact one-to-one match.
* **Providers:** one article per adapter or catalogue group in `providers/`.

## Validating and indexing

```bash
python -m qstudio_api.knowledge --check          # validate only, no database (exit 1 on errors)
DATABASE_URL=… python -m qstudio_api.knowledge   # index (unchanged articles are skipped)
DATABASE_URL=… python -m qstudio_api.knowledge --force
```

The API also indexes on start-up (serialised with an advisory lock), and platform administrators can
call `POST /api/v1/knowledge-copilot/reindex`. Changed articles are updated, removed ones are
**deactivated** (never deleted), and every run is recorded in `knowledge_index_runs`; the
knowledge-health endpoint (`GET /api/v1/knowledge-copilot/health`) lists stale or unverified articles,
unmatched request categories, feedback per article and recent index runs.
