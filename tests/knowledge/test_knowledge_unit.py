"""Knowledge Copilot unit tests (no database, no network)."""
from __future__ import annotations

import ast
import re
import shutil
from pathlib import Path

import pytest

from qstudio_api.knowledge import compose
from qstudio_api.knowledge.content import CATEGORIES, content_hash, load, parse_article
from qstudio_api.knowledge.intents import INTENTS, detect, normalise
from qstudio_quantum.algorithms import LIBRARY
from qstudio_quantum.gates import GATES
from qstudio_quantum.qsir import Circuit

ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE_PKG = ROOT / "apps/api/qstudio_api/knowledge"
GOOD = """---
slug: sample-article
title: Sample
category: product
summary: A sample article.
tags: a, b
aliases: sample alias
keywords: sample
related:
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
This body is long enough to be a valid article body.
"""


def test_shipped_content_is_valid_and_complete():
    b = load()
    assert b.errors == [] and b.warnings == []
    cats = {a.category for a in b.articles}
    assert {"product", "concepts", "gates", "diagnostics", "jobs", "algorithms", "providers"} <= cats
    assert len(b.articles) >= 90
    slugs = {a.slug for a in b.articles}
    # every algorithm in the library has an article, and nothing else is documented as an algorithm template
    lib = {"algorithm-" + k.replace("_", "-") for k in LIBRARY}
    algo_articles = {a.slug for a in b.articles if a.category == "algorithms"} - {"noise-studies"}
    assert lib == algo_articles
    # every gate mapped to an article exists, and every registered gate has a mapping
    assert set(GATES) <= set(compose.GATE_ARTICLE)
    assert set(compose.GATE_ARTICLE.values()) <= slugs
    # job error mappings cover the codes the worker and API actually emit
    codes = {j["error_code"] for j in b.job_errors}
    for c in ("worker_lost", "worker_internal_error", "credential_missing", "provider_error", "results_not_implemented",
              "timeout", "cancelled", "resource_limit", "execution_error", "sdk_not_installed", "plan_limit",
              "quota_exceeded", "budget_exceeded", "result_retrieval_failed", "submission_state_unknown",
              "partial_conversion", "invalid_circuit"):
        assert c in codes, c


def test_error_codes_in_source_are_catalogued():
    """Every error_code literal written by the worker has a catalogue entry (no undocumented failures)."""
    src = (ROOT / "apps/worker/qstudio_worker/main.py").read_text()
    found = set(re.findall(r"error_code = '([a-z_]+)'", src)) | set(re.findall(r'"([a-z_]+)", "[A-Z][^"]+', src))
    found |= {"timeout", "resource_limit", "execution_error", "cancelled", "worker_internal_error"}
    codes = {j["error_code"] for j in load().job_errors}
    missing = {c for c in found if c not in codes and c not in ("failed", "unknown", "cancelled_", "succeeded")}
    assert not missing, missing


def test_content_hash_is_stable_and_sensitive():
    a1, e1 = parse_article(GOOD, "knowledge/product/sample-article.md")
    a2, _ = parse_article(GOOD, "knowledge/product/sample-article.md")
    assert not e1 and a1.content_hash == a2.content_hash
    a3, _ = parse_article(GOOD.replace("long enough", "long  enough!"), "knowledge/product/sample-article.md")
    assert a3.content_hash != a1.content_hash
    assert content_hash({"b": 1, "a": 2}, "x") == content_hash({"a": 2, "b": 1}, "x")


@pytest.mark.parametrize("bad,needle", [
    (GOOD.replace("---\nslug", "slug", 1), "missing front matter"),
    (GOOD.replace("title: Sample\n", ""), "missing required field 'title'"),
    (GOOD.replace("status: verified", "status: maybe"), "status must be one of"),
    (GOOD.replace("slug: sample-article", "slug: Bad Slug"), "invalid slug"),
    (GOOD.replace("category: product", "category: gates"), "category must equal"),
    (GOOD.replace("This body", "<script>alert(1)</script> This body"), "active content"),
    (GOOD.replace("updated: 2026-12-10", "updated: yesterday"), "YYYY-MM-DD"),
    (GOOD.replace("summary: A sample article.", "summary: x\nsecret_field: 1"), "unknown fields"),
])
def test_malformed_content_is_rejected(bad, needle):
    art, errs = parse_article(bad, "knowledge/product/sample-article.md")
    assert art is None and any(needle in e for e in errs), errs


def test_loader_rejects_duplicates_symlinks_and_reads_only_allowed_paths(tmp_path, monkeypatch):
    root = tmp_path / "knowledge"
    shutil.copytree(ROOT / "knowledge", root)
    (root / "product" / "dup.md").write_text(GOOD.replace("sample-article", "what-is-q-studio").replace(
        "knowledge", "knowledge"))
    (root / "secrets").mkdir()
    (root / "secrets" / "leak.md").write_text(GOOD)
    (root / ".env").write_text("SECRET=1")
    outside = tmp_path / "outside.md"
    outside.write_text(GOOD)
    (root / "product" / "linked.md").symlink_to(outside)
    b = load(root)
    assert any("duplicate slug" in e or "file name must equal" in e for e in b.errors)
    paths = {a.source_path for a in b.articles}
    assert not any("secrets" in p or "linked" in p or ".env" in p for p in paths)
    assert all(p.split("/")[1] in CATEGORIES for p in paths)


def test_intent_vocabulary_is_bounded():
    E, D, G = {"worker_lost"}, {"unbound_parameter"}, set(GATES)
    cases = {"Explain this circuit": "EXPLAIN_CIRCUIT", "Why did this job fail?": "DIAGNOSE_JOB",
             "Explain worker_lost": "DIAGNOSE_JOB", "Can this circuit run on IBM?": "CHECK_BACKEND_COMPATIBILITY",
             "How do I export this result?": "EXPORT_HELP", "Show Grover templates": "FIND_ALGORITHM_TEMPLATE",
             "Compare these runs": "COMPARE_RUNS", "What does partial fidelity mean?": "FIND_DOCUMENTATION",
             "Why is this OpenQASM unsupported?": "EXPLAIN_DIAGNOSTIC", "What is the H gate?": "EXPLAIN_GATE",
             "": "UNKNOWN"}
    for q, want in cases.items():
        assert detect(q, None, E, D, G)[0] == want, q
    assert detect("anything", "COMPARE_RUNS", E, D, G)[0] == "COMPARE_RUNS"
    assert detect("anything", "NOT_AN_INTENT", E, D, G)[0] in INTENTS
    assert normalise("a\x00b‮  c" + "x" * 1000) .startswith("ab c") and len(normalise("x" * 1000)) == 300


def test_diagnostic_classifier_uses_catalogue_order():
    assert compose.classify("unsupported", "QuantumCircuit.initialize() is not representable in QSIR", "qiskit")["code"] == "qsir_unrepresentable_api"
    assert compose.classify("unsupported", "nested if_test blocks are not supported", "qiskit")["code"] == "dynamic_control_unsupported"
    assert compose.classify("unsupported", "anything at all", "openqasm3")["code"] == "openqasm_unsupported_statement"
    assert compose.classify("unsupported", "range() bounds must be static integers", "qiskit")["code"] == "not_statically_evaluable"
    assert compose.classify("warning", "Python syntax error: invalid syntax", "qiskit")["code"] == "python_syntax_error"
    assert compose.classify("warning", "Symbolic parameter(s) ['t'] need values before execution", None)["code"] == "unbound_parameter"
    assert compose.classify("generator_warning", "Gate 'ecr' has no Cirq mapping", "cirq")["code"] == "export_gate_unmapped"


def test_structural_patterns_only_when_supported():
    bell = Circuit(num_qubits=2, num_clbits=2); bell.add("h", [0]); bell.add("cx", [0, 1])
    assert "Bell-state" in compose.structural_patterns(bell)[1]
    # CX before any H: no Bell claim
    no = Circuit(num_qubits=2); no.add("cx", [0, 1]); no.add("h", [0])
    assert compose.structural_patterns(no) == {}
    # target already used: no Bell claim
    used = Circuit(num_qubits=2); used.add("x", [1]); used.add("h", [0]); used.add("cx", [0, 1])
    assert compose.structural_patterns(used) == {}
    ghz = Circuit(num_qubits=3); ghz.add("h", [0]); ghz.add("cx", [0, 1]); ghz.add("cx", [1, 2])
    assert "GHZ" in compose.structural_patterns(ghz)[2]


def test_wilson_interval():
    lo, hi = compose._wilson(50, 100)
    assert 0.40 < lo < 0.41 and 0.59 < hi < 0.60
    assert compose._wilson(0, 0) == (0.0, 0.0)


FORBIDDEN = {"requests", "urllib", "urllib3", "httpx", "http", "aiohttp", "socket", "anthropic", "openai",
             "google", "langchain", "llama_index", "ollama", "boto3", "botocore", "subprocess"}


def test_knowledge_code_imports_no_network_or_model_clients():
    for path in list(KNOWLEDGE_PKG.glob("*.py")) + [ROOT / "apps/api/qstudio_api/routes/knowledge.py"]:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            for n in names:
                assert n.split(".")[0] not in FORBIDDEN, f"{path.name} imports {n}"
        assert "api.anthropic.com" not in path.read_text() and "openai" not in path.read_text().lower()


def test_legacy_copilot_has_no_external_call():
    src = (ROOT / "apps/api/qstudio_api/routes/platform.py").read_text()
    assert "api.anthropic.com" not in src and "import requests" not in src
    cfg = (ROOT / "apps/api/qstudio_api/config.py").read_text()
    assert "ANTHROPIC_API_KEY" not in cfg and "COPILOT_MODEL" not in cfg
