"""Bounded, deterministic intent recognition (no language model).

Order of precedence: an explicit intent from an action chip; then exact error
or diagnostic codes in the text; then ordered regular-expression rules; then
documentation search.  Anything else is ``UNKNOWN``.
"""
from __future__ import annotations

import re
import unicodedata

INTENTS = ("EXPLAIN_CIRCUIT", "EXPLAIN_GATE", "EXPLAIN_DIAGNOSTIC", "DIAGNOSE_JOB", "EXPLAIN_RESULT", "COMPARE_RUNS",
           "CHECK_BACKEND_COMPATIBILITY", "FIND_ALGORITHM_TEMPLATE", "FIND_DOCUMENTATION", "EXPORT_HELP", "PROJECT_HELP",
           "PROVIDER_HELP", "QUOTA_HELP", "SECURITY_HELP", "UNKNOWN")

GATE_WORDS = {"hadamard": "h", "cnot": "cx", "toffoli": "ccx", "fredkin": "cswap", "not": "x"}

RULES: list[tuple[str, re.Pattern]] = [
    ("COMPARE_RUNS", re.compile(r"\b(compare|comparison|versus|vs)\b")),
    ("CHECK_BACKEND_COMPATIBILITY", re.compile(r"\bcompatib\w*|\bcan\b.*\b(run|execute|work)\b.*\b(on|with)\b|\brun on (ibm|braket|aws|hardware)")),
    ("EXPORT_HELP", re.compile(r"\b(export|download|csv|pdf|zip)\b")),
    ("EXPLAIN_DIAGNOSTIC", re.compile(r"\b(diagnostics?|unsupported|conversion error|openqasm|qasm)\b")),
    ("DIAGNOSE_JOB", re.compile(r"\b(why did|why is|why was|what went wrong|diagnos\w*|fail(ed|ure)?|stuck|timed? ?out|retry\w*|error code|status timeline)\b")),
    ("EXPLAIN_RESULT", re.compile(r"\b(result|results|histogram|counts|outcomes?|probabilit\w*)\b")),
    ("EXPLAIN_GATE", re.compile(r"\b(gate|selected gate)\b")),
    ("EXPLAIN_CIRCUIT", re.compile(r"\b(explain|describe|what does) (this|the|my|selected)? ?circuit\b|\bcircuit\b.*\b(explain|do)\b")),
    ("FIND_ALGORITHM_TEMPLATE", re.compile(r"\b(template|templates|algorithm|algorithms|grover|ghz|bell|qft|fourier|shor|vqe|qaoa|qml|deutsch|bernstein|simon|teleport\w*|superdense|phase estimation)\b")),
    ("QUOTA_HELP", re.compile(r"\b(quota|plan limit|limit|limits|plan|concurren\w*)\b")),
    ("SECURITY_HELP", re.compile(r"\b(security|privacy|secret|encrypt\w*|leak|external ai|llm)\b")),
    ("PROVIDER_HELP", re.compile(r"\b(provider|providers|credential\w*|ibm|braket|aws|api key|backend|hardware|budget|cost)\b")),
    ("PROJECT_HELP", re.compile(r"\b(project|projects|share|sharing|workspace|member|members|role|roles|permission\w*)\b")),
]

DOC_CATEGORY = {"EXPORT_HELP": ("product",), "PROVIDER_HELP": ("providers", "product"), "QUOTA_HELP": ("product",),
                "SECURITY_HELP": ("product",), "PROJECT_HELP": ("product",), "FIND_ALGORITHM_TEMPLATE": ("algorithms",)}


def normalise(q: str | None) -> str:
    q = unicodedata.normalize("NFKC", q or "")
    q = "".join(ch for ch in q if ch.isprintable())
    return re.sub(r"\s+", " ", q).strip()[:300]


def detect(query: str, explicit: str | None, known_error_codes: set[str], known_diag_codes: set[str],
           gate_names: set[str]) -> tuple[str, dict]:
    q = normalise(query).lower()
    extra: dict = {}
    tokens = set(re.findall(r"[a-z][a-z0-9_]+", q))
    err = sorted(tokens & known_error_codes)
    diag = sorted(tokens & known_diag_codes)
    if err:
        extra["error_code"] = err[0]
    if diag:
        extra["diagnostic_code"] = diag[0]
    m = re.search(r"\b([a-z]{1,6})\s+gate\b|\bwhat is (?:an? |the )?([a-z]{1,8})\b", q)
    gate = None
    for cand in ([m.group(1), m.group(2)] if m else []) + sorted(tokens):
        if cand and (cand in gate_names or cand in GATE_WORDS):
            gate = GATE_WORDS.get(cand, cand)
            if m and cand in (m.group(1), m.group(2)):
                break
    if gate and (m or "gate" in tokens):
        extra["gate"] = gate
    if explicit in INTENTS and explicit != "UNKNOWN":
        return explicit, extra
    if not q:
        return "UNKNOWN", extra
    if diag and not err:
        return "EXPLAIN_DIAGNOSTIC", extra
    if err:
        return "DIAGNOSE_JOB", extra
    if "gate" in extra and re.search(r"\bgate\b|what is", q):
        return "EXPLAIN_GATE", extra
    for intent, rx in RULES:
        if rx.search(q):
            return intent, extra
    return "FIND_DOCUMENTATION", extra
