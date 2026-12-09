"""Version-controlled knowledge content: loading and validation.

Only these locations are read (no arbitrary traversal):

* ``knowledge/<category>/*.md`` for the categories in ``CATEGORIES``;
* ``knowledge/mappings/diagnostics.json`` and ``knowledge/mappings/job_errors.json``.

Symlinks, files outside the knowledge root, hidden files and files larger than
``MAX_BYTES`` are rejected.  Articles are Markdown with a small ``key: value``
front-matter block (list fields are comma-separated) so no YAML dependency is
needed.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import REPO_ROOT

CATEGORIES = ("product", "concepts", "gates", "diagnostics", "jobs", "algorithms", "providers", "exports",
              "templates", "glossary")
REQUIRED = ("slug", "title", "category", "summary", "product_version", "status", "visibility", "updated")
LIST_FIELDS = ("tags", "aliases", "keywords", "related")
STATUSES = ("verified", "draft", "deprecated")
VISIBILITY = ("authenticated", "admin")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,118}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_BYTES = 200_000
RETRY_POLICIES = ("safe_rerun", "fix_then_rerun", "check_provider_first", "retry_collection_only", "not_applicable",
                  "contact_admin")
CHARGES = ("no", "only_if_resubmitted", "already_possible")


def knowledge_root() -> Path:
    return Path(os.environ.get("QSTUDIO_KNOWLEDGE_DIR") or (REPO_ROOT / "knowledge")).resolve()


@dataclass
class Article:
    slug: str
    title: str
    category: str
    summary: str
    body: str
    tags: list[str]
    aliases: list[str]
    keywords: list[str]
    related: list[str]
    product_version: str
    status: str
    visibility: str
    updated: str
    source_path: str
    content_hash: str


@dataclass
class Bundle:
    articles: list[Article] = field(default_factory=list)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)
    job_errors: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def bundle_hash(self) -> str:
        h = hashlib.sha256()
        for a in sorted(self.articles, key=lambda a: a.slug):
            h.update(a.content_hash.encode())
        h.update(json.dumps(self.diagnostics, sort_keys=True).encode())
        h.update(json.dumps(self.job_errors, sort_keys=True).encode())
        return "sha256:" + h.hexdigest()

    def report(self) -> dict[str, Any]:
        return {"articles": len(self.articles), "diagnostic_mappings": len(self.diagnostics),
                "job_error_mappings": len(self.job_errors), "errors": self.errors, "warnings": self.warnings,
                "bundle_hash": self.bundle_hash,
                "by_category": {c: sum(1 for a in self.articles if a.category == c) for c in CATEGORIES
                                if any(a.category == c for a in self.articles)}}


def content_hash(meta: dict[str, Any], body: str) -> str:
    canon = json.dumps({k: meta[k] for k in sorted(meta)}, sort_keys=True, ensure_ascii=False) + "\n" + body.strip()
    return "sha256:" + hashlib.sha256(canon.encode()).hexdigest()


def parse_article(text: str, rel: str) -> tuple[Article | None, list[str]]:
    """Parse one Markdown article. Returns (article, errors)."""
    errs: list[str] = []
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return None, [f"{rel}: missing front matter"]
    end = text.find("\n---\n", 4)
    if end < 0:
        return None, [f"{rel}: unterminated front matter"]
    meta: dict[str, Any] = {}
    for n, line in enumerate(text[4:end].split("\n"), start=2):
        if not line.strip():
            continue
        if ":" not in line:
            errs.append(f"{rel}:{n}: expected 'key: value'")
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if k in meta:
            errs.append(f"{rel}:{n}: duplicate key {k}")
        meta[k] = [x.strip() for x in v.split(",") if x.strip()] if k in LIST_FIELDS else v
    body = text[end + 5:].strip()
    for k in REQUIRED:
        if not meta.get(k):
            errs.append(f"{rel}: missing required field '{k}'")
    for k in LIST_FIELDS:
        meta.setdefault(k, [])
    unknown = set(meta) - set(REQUIRED) - set(LIST_FIELDS)
    if unknown:
        errs.append(f"{rel}: unknown fields {sorted(unknown)}")
    if meta.get("slug") and not SLUG.match(meta["slug"]):
        errs.append(f"{rel}: invalid slug '{meta['slug']}'")
    if meta.get("slug") and Path(rel).stem != meta["slug"]:
        errs.append(f"{rel}: file name must equal the slug")
    if meta.get("category") and meta["category"] != Path(rel).parent.name:
        errs.append(f"{rel}: category must equal the directory name")
    if meta.get("status") and meta["status"] not in STATUSES:
        errs.append(f"{rel}: status must be one of {STATUSES}")
    if meta.get("visibility") and meta["visibility"] not in VISIBILITY:
        errs.append(f"{rel}: visibility must be one of {VISIBILITY}")
    if meta.get("updated") and not DATE.match(meta["updated"]):
        errs.append(f"{rel}: updated must be YYYY-MM-DD")
    if len(body) < 20:
        errs.append(f"{rel}: body is empty or too short")
    if re.search(r"<\s*(script|iframe|object|embed|style)\b|javascript:", body, re.I):
        errs.append(f"{rel}: active content (script/iframe/javascript:) is not allowed")
    if errs:
        return None, errs
    return Article(slug=meta["slug"], title=meta["title"], category=meta["category"], summary=meta["summary"], body=body,
                   tags=meta["tags"], aliases=[a.lower() for a in meta["aliases"]], keywords=[k.lower() for k in meta["keywords"]],
                   related=meta["related"], product_version=meta["product_version"], status=meta["status"],
                   visibility=meta["visibility"], updated=meta["updated"], source_path=rel,
                   content_hash=content_hash(meta, body)), []


def _safe_files(root: Path, sub: str, pattern: str) -> list[Path]:
    d = root / sub
    if not d.is_dir() or d.is_symlink():
        return []
    out = []
    for p in sorted(d.glob(pattern)):
        if p.name.startswith(".") or p.is_symlink() or not p.is_file():
            continue
        if root not in p.resolve().parents:
            continue
        out.append(p)
    return out


def _read(p: Path, root: Path, b: Bundle) -> str | None:
    rel = str(p.relative_to(root))
    if p.stat().st_size > MAX_BYTES:
        b.errors.append(f"{rel}: larger than {MAX_BYTES} bytes")
        return None
    try:
        return p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        b.errors.append(f"{rel}: not UTF-8 text")
        return None


def load(root: Path | None = None) -> Bundle:
    root = (root or knowledge_root()).resolve()
    b = Bundle()
    if not root.is_dir():
        b.errors.append(f"knowledge directory not found: {root}")
        return b
    seen: dict[str, str] = {}
    for cat in CATEGORIES:
        for p in _safe_files(root, cat, "*.md"):
            text = _read(p, root, b)
            if text is None:
                continue
            rel = f"knowledge/{p.relative_to(root)}"
            art, errs = parse_article(text, rel)
            b.errors.extend(errs)
            if art is None:
                continue
            if art.slug in seen:
                b.errors.append(f"{rel}: duplicate slug '{art.slug}' (also in {seen[art.slug]})")
                continue
            seen[art.slug] = rel
            b.articles.append(art)
    for a in b.articles:
        for r in a.related:
            if r not in seen:
                b.warnings.append(f"{a.source_path}: related article '{r}' does not exist")
    # mappings
    for name, target in (("diagnostics.json", b.diagnostics), ("job_errors.json", b.job_errors)):
        files = [p for p in _safe_files(root, "mappings", "*.json") if p.name == name]
        if not files:
            b.errors.append(f"knowledge/mappings/{name}: missing")
            continue
        text = _read(files[0], root, b)
        try:
            data = json.loads(text or "")
        except ValueError as e:
            b.errors.append(f"knowledge/mappings/{name}: invalid JSON ({e})")
            continue
        target.extend(data if isinstance(data, list) else [])
    codes = set()
    for d in b.diagnostics:
        for k in ("code", "title", "explanation", "convertible", "runnable", "match", "document_slug"):
            if k not in d:
                b.errors.append(f"diagnostics.json: entry {d.get('code')} missing '{k}'")
        if d.get("convertible") not in ("yes", "no", "partial"):
            b.errors.append(f"diagnostics.json: {d.get('code')} convertible must be yes/no/partial")
        try:
            re.compile(d.get("match", {}).get("pattern", ""))
        except re.error:
            b.errors.append(f"diagnostics.json: {d.get('code')} has an invalid pattern")
        if d.get("document_slug") not in seen:
            b.errors.append(f"diagnostics.json: {d.get('code')} links to unknown article {d.get('document_slug')}")
        codes.add(d.get("code"))
    for j in b.job_errors:
        for k in ("error_code", "document_slug", "title", "explanation", "retry_policy", "may_incur_provider_charge"):
            if k not in j:
                b.errors.append(f"job_errors.json: entry {j.get('error_code')} missing '{k}'")
        if j.get("retry_policy") not in RETRY_POLICIES:
            b.errors.append(f"job_errors.json: {j.get('error_code')} has invalid retry_policy")
        if j.get("may_incur_provider_charge") not in CHARGES:
            b.errors.append(f"job_errors.json: {j.get('error_code')} has invalid may_incur_provider_charge")
        if j.get("document_slug") not in seen:
            b.errors.append(f"job_errors.json: {j.get('error_code')} links to unknown article {j.get('document_slug')}")
    return b


def mapping_hash(entry: dict[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(entry, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
