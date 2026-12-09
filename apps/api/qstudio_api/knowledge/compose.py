"""Deterministic response composer for Knowledge Copilot.

Every answer is assembled from templates, verified database facts and approved
knowledge articles.  No language model, no embeddings, no network access, no
code execution (source files are only *parsed* statically).  Context objects are
resolved only after authentication, RLS and project-role checks; foreign or
unknown identifiers produce the same "not found" error.
"""
from __future__ import annotations

import math
import re
import uuid
from functools import lru_cache
from typing import Any

from qstudio_quantum.gates import GATES
from qstudio_quantum.generators import GENERATORS, generate
from qstudio_quantum.qsir import Circuit, QSIRError, circuit_metrics, free_symbols, is_dynamic, validate

from ..db import Tx
from ..http import ApiError, not_found
from ..services.access import require_project
from .content import load
from .intents import DOC_CATEGORY, detect, normalise
from .search import brief, search

NOT_ENOUGH = "Q-Studio does not have enough verified information to answer this."
UNKNOWN_HELP = ["Explain selected circuit", "Diagnose selected run", "Explain selected diagnostic",
                "Compare selected experiments", "Check backend compatibility", "Search Q-Studio documentation"]

SRC = {"qsir": "Verified from QSIR", "static_analysis": "Verified from static analysis",
       "job_timeline": "Verified from job timeline", "job_record": "Verified from the job record",
       "result": "Verified from the stored result", "capability": "Verified from provider capability data",
       "snapshot": "Verified from a stored backend snapshot", "docs": "Verified from Q-Studio documentation",
       "gate_registry": "Verified from the gate registry", "mapping": "Verified from the Q-Studio error catalogue",
       "plan": "Verified from your plan", "unavailable": "Unavailable from this result",
       "unsupported": "Unsupported by this backend", "general": "General explanation (Q-Studio knowledge)"}

GATE_ARTICLE = {"h": "gate-h", "x": "gate-pauli", "y": "gate-pauli", "z": "gate-pauli", "id": "gate-pauli",
                "s": "gate-phase", "sdg": "gate-phase", "t": "gate-phase", "tdg": "gate-phase", "sx": "gate-phase",
                "sxdg": "gate-phase", "p": "gate-phase", "rx": "gate-rotations", "ry": "gate-rotations",
                "rz": "gate-rotations", "u": "gate-rotations", "cx": "gate-cx", "cy": "gate-cz", "cz": "gate-cz",
                "ch": "gate-cz", "swap": "gate-swap", "iswap": "gate-swap", "ecr": "gate-swap",
                "crx": "gate-controlled-rotations", "cry": "gate-controlled-rotations", "crz": "gate-controlled-rotations",
                "cp": "gate-controlled-rotations", "rxx": "gate-controlled-rotations", "ryy": "gate-controlled-rotations",
                "rzz": "gate-controlled-rotations", "ccx": "gate-multi", "cswap": "gate-multi",
                "measure": "gate-measure-reset-barrier", "reset": "gate-measure-reset-barrier",
                "barrier": "gate-measure-reset-barrier"}
PROVIDER_WORDS = {"ibm": "ibm_quantum", "braket": "amazon_braket", "aws": "amazon_braket", "local": "qstudio_local",
                  "simulator": "qstudio_local"}
RETRY_TEXT = {
    "safe_rerun": "Re-running is safe: it creates a new run with the same configuration.",
    "fix_then_rerun": "Fix the cause first; re-running unchanged will fail the same way.",
    "check_provider_first": "Check the provider console before doing anything: the provider job may exist or may have run.",
    "retry_collection_only": "Retry result retrieval only. It re-reads results and never resubmits the circuit.",
    "not_applicable": "No retry is needed.",
    "contact_admin": "This needs an administrator (worker image or deployment configuration); re-running will not help.",
}
CHARGE_TEXT = {"no": "No provider charge is involved.",
               "only_if_resubmitted": "A new hardware submission would be a new provider job that your provider may charge for.",
               "already_possible": "The provider may already have charged for this job; check your provider account."}


class Response:
    def __init__(self, intent: str, title: str = "", summary: str = "", confidence: str = "verified"):
        self.d: dict[str, Any] = {"intent": intent, "confidence": confidence, "title": title, "summary": summary,
                                  "facts": [], "sections": [], "warnings": [], "limitations": [], "recommended_actions": [],
                                  "sources": [], "related_articles": [], "context": {}, "unsupported_reason": None}

    def fact(self, label: str, value: Any, source: str) -> "Response":
        self.d["facts"].append({"label": label, "value": value, "source": source, "source_label": SRC[source]})
        return self

    def source(self, kind: str, ref: str, href: str | None = None) -> "Response":
        s = {"kind": kind, "label": SRC[kind], "ref": ref, "href": href}
        if s not in self.d["sources"]:
            self.d["sources"].append(s)
        return self

    def action(self, kind: str, label: str, href: str | None = None, manual: bool = False, note: str | None = None):
        self.d["recommended_actions"].append({"kind": kind, "label": label, "href": href, "manual": manual, "note": note})
        return self

    def section(self, title: str, rows: list[dict], source: str, note: str | None = None):
        self.d["sections"].append({"title": title, "rows": rows, "source": source, "source_label": SRC[source], "note": note})
        return self

    def out(self) -> dict:
        return self.d


@lru_cache(maxsize=1)
def _bundle():
    return load()


def _diag_rules() -> list[dict]:
    return _bundle().diagnostics


def classify(kind: str, text: str, framework: str | None) -> dict:
    """Map a static-analysis or generator message to its catalogue entry (first match wins)."""
    fw = (framework or "").lower()
    for d in _diag_rules():
        m = d.get("match", {})
        if m.get("kind") != kind:
            continue
        if m.get("framework") and not fw.startswith(m["framework"]):
            continue
        if re.search(m.get("pattern", "."), text or ""):
            return d
    return {"code": "unclassified", "title": "Unclassified diagnostic", "explanation": NOT_ENOUGH, "convertible": "no",
            "runnable": "Unknown.", "alternatives": [], "document_slug": "static-analysis"}


def _uuid(v: Any, what: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(v))
    except (ValueError, TypeError):
        raise not_found(what)


# ------------------------------------------------------------------ context loaders (permission-checked)
def load_circuit(t: Tx, user_id, circuit_id) -> tuple[dict, dict]:
    row = t.fetchone("SELECT * FROM circuits WHERE id = $1 AND deleted_at IS NULL", _uuid(circuit_id, "Circuit"))
    if not row:
        raise not_found("Circuit")
    p = require_project(t, user_id, row["project_id"])
    return row, p


def load_job(t: Tx, user_id, job_id) -> tuple[dict, dict]:
    from ..routes.jobs import job_for_user
    return job_for_user(t, user_id, str(_uuid(job_id, "Job")))


def load_file(t: Tx, user_id, file_id) -> tuple[dict, dict]:
    row = t.fetchone("SELECT * FROM project_files WHERE id = $1 AND deleted_at IS NULL", _uuid(file_id, "File"))
    if not row:
        raise not_found("File")
    p = require_project(t, user_id, row["project_id"])
    return row, p


def _job_link(j: dict) -> str:
    return f"/app/projects/{j['project_id']}/jobs/{j['id']}"


# ------------------------------------------------------------------ circuit explanations
def _op_label(op) -> str:
    g = GATES.get(op.gate)
    name = (g.label if g else op.gate).upper() if op.gate not in ("measure", "reset", "barrier") else op.gate
    if op.gate == "measure":
        return f"measure q{op.qubits[0]} → c{op.clbits[0]}"
    nc = g.num_controls if g else 0
    params = f"({', '.join(str(p) for p in op.params)})" if op.params else ""
    if nc and len(op.qubits) > nc:
        return f"{name}{params} {', '.join('q%d' % q for q in op.qubits[:nc])} → {', '.join('q%d' % q for q in op.qubits[nc:])}"
    return f"{name}{params} {', '.join('q%d' % q for q in op.qubits)}"


def structural_patterns(c: Circuit) -> dict[int, str]:
    """Deterministic pattern notes keyed by operation index (only where the structure supports them)."""
    notes: dict[int, str] = {}
    touched: set[int] = set()
    first_h: dict[int, int] = {}
    ent_set: dict[int, set[int]] = {}
    for i, op in enumerate(c.operations):
        if op.gate == "barrier":
            continue
        if op.condition is not None:
            touched.update(op.qubits)
            continue
        if op.gate == "h" and op.qubits[0] not in touched:
            first_h[op.qubits[0]] = i
        elif op.gate == "cx":
            ctl, tgt = op.qubits
            if ctl in first_h and tgt not in touched and first_h[ctl] == max(
                    k for k, o in enumerate(c.operations[:i]) if ctl in o.qubits and o.gate != "barrier"):
                notes[i] = (f"In this circuit it follows H(q{ctl}) with q{tgt} still in |0⟩, so it contributes to a "
                            f"Bell-state preparation pattern on (q{ctl}, q{tgt}).")
                ent_set[ctl] = {ctl, tgt}
            else:
                for root, members in ent_set.items():
                    if ctl in members and tgt not in touched:
                        members.add(tgt)
                        if len(members) >= 3:
                            notes[i] = (f"It extends a GHZ-style pattern from H(q{root}) to {len(members)} qubits "
                                        f"(q{tgt} was still in |0⟩).")
                        break
        touched.update(op.qubits)
    return notes


def explain_circuit(t: Tx, user_id, b: dict, r: Response, gate_only: int | None = None) -> None:
    j = None
    if b.get("circuit_id"):
        row, p = load_circuit(t, user_id, b["circuit_id"])
        qsir, name, framework, href = row["qsir"], row["name"], row["source_framework"], f"/app/circuits/{row['id']}"
        conv = None
        r.d["context"].update(project={"id": p["id"], "name": p["name"]}, circuit={"id": row["id"], "name": name})
    elif b.get("job_id"):
        j, p = load_job(t, user_id, b["job_id"])
        spec = j["spec"] or {}
        qsir = spec.get("circuit")
        if not qsir:
            r.d.update(confidence="unavailable", title="No circuit for this run",
                       summary="This run executed source natively; Q-Studio does not infer circuits from arbitrary programs.")
            r.d["unsupported_reason"] = "native_execution"
            return
        name, framework, href = f"Run {str(j['id'])[:8]}", spec.get("framework") or "QSIR", _job_link(j)
        conv = spec.get("conversion")
        r.d["context"].update(project={"id": p["id"], "name": p["name"]}, job={"id": j["id"]})
    else:
        r.d.update(confidence="unavailable", title="Select a circuit",
                   summary="Open a circuit or a run first, then choose Explain circuit.")
        r.d["unsupported_reason"] = "no_context"
        return
    try:
        c = Circuit.from_dict(qsir)
        validate(c)
    except (QSIRError, KeyError, TypeError, ValueError):
        r.d.update(confidence="unavailable", title="Circuit could not be read", summary=NOT_ENOUGH)
        return
    ref = f"circuit {c.content_hash()[:19]}"
    r.source("qsir", ref, href)
    if gate_only is not None:
        if not (0 <= gate_only < len(c.operations)):
            raise ApiError(422, "invalid_gate_index", f"This circuit has {len(c.operations)} operations")
        op = c.operations[gate_only]
        _gate_rows(c, [(gate_only, op)], r, structural_patterns(c))
        r.d.update(title=_op_label(op), summary=f"Operation {gate_only} of {name}.")
        return
    m = circuit_metrics(c)
    syms = sorted(set().union(*[free_symbols(pv) for op in c.operations for pv in op.params]) if c.operations else set())
    r.d.update(title=f"Circuit: {name}",
               summary=f"{m['num_qubits']} qubits, {m['num_clbits']} classical bits, {m['size']} operations, depth {m['depth']}.")
    for label, val in (("Framework / origin", framework), ("Qubits", m["num_qubits"]), ("Classical bits", m["num_clbits"]),
                       ("Operations (size)", m["size"]), ("Depth", m["depth"]), ("Two-qubit gates", m["two_qubit_gates"]),
                       ("Multi-qubit gates", m["multi_qubit_gates"]), ("Measurements", m["measurements"]),
                       ("T count", m["t_count"]), ("Dynamic (mid-circuit measurement / feed-forward)", "yes" if m["dynamic"] else "no"),
                       ("Gate counts", ", ".join(f"{k}×{v}" for k, v in sorted(m["gate_counts"].items()))),
                       ("Parameter symbols", ", ".join(syms) if syms else "none"), ("Circuit hash", c.content_hash())):
        r.fact(label, val, "qsir")
    if j is not None and j.get("source_hash"):
        r.fact("Source hash", j["source_hash"], "job_record")
    if conv:
        r.fact("Conversion fidelity", conv.get("fidelity"), "static_analysis")
        if conv.get("unsupported"):
            r.d["warnings"].append(f"{len(conv['unsupported'])} construct(s) were not converted; see Explain diagnostics.")
    opaque = (c.metadata or {}).get("opaque") if isinstance(c.metadata, dict) else None
    if opaque:
        r.d["warnings"].append(f"{len(opaque)} source statement(s) are kept as opaque text and are not part of the circuit.")
    notes = structural_patterns(c)
    _gate_rows(c, list(enumerate(c.operations))[:80], r, notes)
    if len(c.operations) > 80:
        r.d["limitations"].append(f"Only the first 80 of {len(c.operations)} operations are explained.")
    ent = [i for i, op in enumerate(c.operations) if len(op.qubits) >= 2 and op.gate != "barrier"]
    r.fact("Entanglement-relevant operations", ", ".join(_op_label(c.operations[i]) for i in ent[:12]) or "none", "qsir")
    meas = [op for op in c.operations if op.gate == "measure"]
    if not meas:
        r.d["warnings"].append("The circuit has no measurements: simulations return no counts and hardware cannot run it.")
    elif m["dynamic"]:
        r.d["warnings"].append("Some measurements are mid-circuit (dynamic circuit): supported by the local simulator, "
                               "not by the current hardware adapters.")
    else:
        r.fact("Measurements", "all terminal", "qsir")
    if syms:
        r.d["warnings"].append(f"Symbols {', '.join(syms)} must be bound before running.")
    exports = []
    for target in GENERATORS:
        try:
            g = generate(c, target)
            exports.append({"label": target, "value": f"{g.fidelity}" + (f" · {len(g.warnings)} warning(s)" if g.warnings else ""),
                            "source": "static_analysis"})
        except Exception:  # noqa: BLE001 - a generator failure is reported, never hidden
            exports.append({"label": target, "value": "not available", "source": "static_analysis"})
    r.section("Export formats (code generation fidelity)", exports, "static_analysis",
              "Diagrams (SVG/PNG/PDF) are available for every circuit.")
    _local_compat(c, m, r)
    algo = (j["spec"] or {}).get("algorithm_id") if j is not None else None
    related = ["qsir-overview", "circuit-depth", "circuit-size"]
    if algo:
        r.fact("Algorithm template", algo, "job_record")
        related.insert(0, "algorithm-" + algo.replace("_", "-"))
    if any("Bell" in v for v in notes.values()):
        related.insert(0, "algorithm-bell")
    if any("GHZ" in v for v in notes.values()):
        related.insert(0, "algorithm-ghz")
    r.d["related_articles"] = brief(t, related)
    r.action("open", "Open circuit" if b.get("circuit_id") else "Open run", href)
    r.action("intent", "Check backend compatibility", None, note="CHECK_BACKEND_COMPATIBILITY")


def _gate_rows(c: Circuit, ops: list, r: Response, notes: dict[int, str]) -> None:
    rows = []
    for i, op in ops:
        g = GATES.get(op.gate)
        rows.append({"index": i, "label": _op_label(op),
                     "role": g.description if g else "Not in the gate registry",
                     "context": notes.get(i), "condition": (f"if c{op.condition.clbits} == {op.condition.value}"
                                                           if op.condition else None),
                     "article": GATE_ARTICLE.get(op.gate), "source": "gate_registry"})
    r.section("Gate-by-gate", rows, "gate_registry",
              "Gate roles come from the gate registry (general explanation). Pattern notes are derived from this circuit's "
              "QSIR structure and appear only where the structure supports them.")
    r.source("gate_registry", "qstudio_quantum.gates")


def _local_compat(c: Circuit, m: dict, r: Response) -> None:
    from qstudio_quantum.simulator import MAX_DENSITY_QUBITS, MAX_STATEVECTOR_QUBITS
    rows = [{"label": "Local statevector", "value": "within the engine limit" if m["num_qubits"] <= MAX_STATEVECTOR_QUBITS
             else f"exceeds {MAX_STATEVECTOR_QUBITS} qubits", "source": "capability"},
            {"label": "Local density matrix", "value": "within the engine limit" if m["num_qubits"] <= MAX_DENSITY_QUBITS
             else f"exceeds {MAX_DENSITY_QUBITS} qubits", "source": "capability"}]
    hw = "not accepted (dynamic circuit)" if m["dynamic"] else ("not accepted (no measurements)" if not m["measurements"]
                                                               else "structure accepted; backend limits need a compatibility check")
    rows.append({"label": "Hardware adapters (IBM, Braket)", "value": hw, "source": "capability"})
    r.section("Compatibility summary", rows, "capability", "Plan limits may be lower than engine limits.")


# ------------------------------------------------------------------ diagnostics
def _diagnostics_from_conversion(conv: dict) -> list[dict]:
    fw = conv.get("framework")
    out = []
    for n, u in enumerate(conv.get("unsupported") or []):
        d = classify("unsupported", u.get("reason", ""), fw)
        out.append({"id": f"u{n}", "code": d["code"], "severity": "error", "line": u.get("line"), "framework": fw,
                    "construct": u.get("construct"), "reason": u.get("reason"), "entry": d})
    for n, w in enumerate(conv.get("warnings") or []):
        d = classify("warning", w.get("message", ""), fw)
        out.append({"id": f"w{n}", "code": d["code"], "severity": "warning", "line": w.get("line"), "framework": fw,
                    "construct": None, "reason": w.get("message"), "entry": d})
    return out


def explain_diagnostic(t: Tx, user_id, b: dict, r: Response, code_hint: str | None) -> None:
    diags: list[dict] = []
    fidelity = None
    href = None
    if b.get("file_id"):
        from qstudio_quantum.parsers import parse_source
        f, p = load_file(t, user_id, b["file_id"])
        if f["content"] is None:
            r.d.update(confidence="unavailable", title="Binary or large file", summary=NOT_ENOUGH)
            return
        res = parse_source(f["content"], None)   # static parsing only: the file is never executed
        conv = {k: v for k, v in res.to_dict().items() if k != "circuit"}
        diags, fidelity = _diagnostics_from_conversion(conv), conv["fidelity"]
        href = f"/app/projects/{p['id']}/code"
        r.source("static_analysis", f"{f['path']} (sha256 of content not stored here)", href)
        r.d["context"].update(project={"id": p["id"], "name": p["name"]}, file={"id": f["id"], "path": f["path"]})
        r.fact("Framework", conv.get("framework"), "static_analysis")
    elif b.get("job_id"):
        j, p = load_job(t, user_id, b["job_id"])
        conv = (j["spec"] or {}).get("conversion")
        href = _job_link(j)
        r.d["context"].update(project={"id": p["id"], "name": p["name"]}, job={"id": j["id"]})
        if not conv:
            r.d.update(confidence="unavailable", title="No conversion diagnostics",
                       summary="This run was not converted from source code, so it has no static-analysis diagnostics.")
            return
        diags, fidelity = _diagnostics_from_conversion(conv), conv.get("fidelity")
        r.source("static_analysis", f"conversion report of run {str(j['id'])[:8]}", href)
        r.fact("Framework", conv.get("framework"), "static_analysis")
    elif b.get("circuit_id"):
        row, p = load_circuit(t, user_id, b["circuit_id"])
        c = Circuit.from_dict(row["qsir"])
        href = f"/app/circuits/{row['id']}"
        r.d["context"].update(project={"id": p["id"], "name": p["name"]}, circuit={"id": row["id"], "name": row["name"]})
        n = 0
        for target in GENERATORS:
            try:
                g = generate(c, target)
            except Exception:  # noqa: BLE001
                continue
            for w in g.warnings:
                d = classify("generator_warning", w.get("message", ""), target)
                diags.append({"id": f"g{n}", "code": d["code"], "severity": "info", "line": None, "framework": target,
                              "construct": w.get("op_id"), "reason": w.get("message"), "entry": d})
                n += 1
        for w in validate(c):
            d = classify("warning", w.get("message", ""), None)
            diags.append({"id": f"v{n}", "code": d["code"], "severity": "warning", "line": None, "framework": "qsir",
                          "construct": w.get("op_id"), "reason": w.get("message"), "entry": d})
            n += 1
        r.source("static_analysis", "QSIR validation and code generation", href)
    elif code_hint:
        d = next((x for x in _diag_rules() if x["code"] == code_hint), None)
        if not d:
            r.d.update(confidence="unavailable", title="Unknown diagnostic code", summary=NOT_ENOUGH)
            return
        _diag_entry(r, {"code": d["code"], "entry": d, "severity": None, "line": None, "framework": None, "reason": None})
        r.d.update(title=f"{d['title']} ({d['code']})", summary=d["explanation"])
        r.d["related_articles"] = brief(t, [d["document_slug"], "static-analysis", "conversion-fidelity"])
        r.source("docs", d["document_slug"], f"/app/copilot?article={d['document_slug']}")
        return
    else:
        r.d.update(confidence="unavailable", title="Select a file, run or circuit",
                   summary="Choose a source file, a run converted from code, or a circuit, then explain its diagnostics.")
        r.d["unsupported_reason"] = "no_context"
        return
    if fidelity:
        r.fact("Conversion fidelity", fidelity, "static_analysis")
    sel = b.get("diagnostic_id")
    if sel:
        chosen = next((d for d in diags if d["id"] == sel), None)
        if not chosen:
            raise ApiError(404, "not_found", "Diagnostic not found for this context")
        _diag_entry(r, chosen)
        e = chosen["entry"]
        r.d.update(title=f"{e['title']} ({chosen['code']})", summary=e["explanation"])
        r.d["related_articles"] = brief(t, [e["document_slug"], "static-analysis", "conversion-fidelity"])
    else:
        r.d.update(title=f"{len(diags)} diagnostic(s)" if diags else "No diagnostics",
                   summary="Each diagnostic is classified by Q-Studio's deterministic catalogue." if diags
                   else "Static analysis reported no unsupported constructs or warnings for this context.")
        r.section("Diagnostics", [{"id": d["id"], "code": d["code"], "severity": d["severity"], "line": d["line"],
                                   "framework": d["framework"], "reason": d["reason"], "construct": d["construct"],
                                   "title": d["entry"]["title"], "article": d["entry"]["document_slug"]} for d in diags],
                  "static_analysis")
        r.d["related_articles"] = brief(t, ["static-analysis", "conversion-fidelity"]
                                        + [d["entry"]["document_slug"] for d in diags][:4])
    r.action("open", "Open source", href)


def _diag_entry(r: Response, d: dict) -> None:
    e = d["entry"]
    r.fact("Diagnostic code", d["code"], "static_analysis" if d.get("reason") else "mapping")
    for label, key in (("Severity", "severity"), ("Line", "line"), ("Framework", "framework"), ("Construct", "construct")):
        if d.get(key) is not None:
            r.fact(label, d[key], "static_analysis")
    if d.get("reason"):
        r.fact("Reason reported by the analyser", d["reason"], "static_analysis")
    r.fact("Can Q-Studio convert it?", e["convertible"], "mapping")
    r.fact("Can it run?", e["runnable"], "mapping")
    alts = e.get("alternatives") or []
    r.section("Known supported alternatives", [{"label": a, "value": "", "source": "mapping"} for a in alts]
              or [{"label": "none verified", "value": "", "source": "mapping"}], "mapping",
              "Alternatives are not claimed to be equivalent rewrites of your code.")
    r.source("mapping", f"diagnostic {d['code']}")


# ------------------------------------------------------------------ job diagnosis
def _mapping(t: Tx, code: str | None) -> dict | None:
    if not code:
        return None
    return t.fetchone("SELECT * FROM knowledge_job_error_mappings WHERE error_code = $1 AND active", code)


def diagnose_job(t: Tx, user_id, b: dict, r: Response, code_hint: str | None) -> None:
    if not b.get("job_id"):
        m = _mapping(t, code_hint)
        if not m:
            r.d.update(confidence="unavailable", title="Select a run", summary="Open a run (or name an error code) to diagnose it.")
            r.d["unsupported_reason"] = "no_context"
            return
        r.d.update(title=f"{m['title']} ({m['error_code']})", summary=m["explanation_template"])
        r.fact("Error code", m["error_code"], "mapping")
        r.fact("Retry guidance", RETRY_TEXT[m["retry_policy"]], "mapping")
        r.fact("Provider charges", CHARGE_TEXT[m["may_incur_provider_charge"]], "mapping")
        if m["not_verified"]:
            r.d["limitations"].append("Not verified by Q-Studio: " + m["not_verified"])
        r.d["limitations"].append("General explanation of the code; select a run for evidence from its timeline.")
        r.source("mapping", f"error {m['error_code']}")
        r.d["related_articles"] = brief(t, [m["document_slug"], "job-statuses", "job-timeline"])
        return
    j, p = load_job(t, user_id, b["job_id"])
    href = _job_link(j)
    hw = j["mode"] == "provider"
    r.d["context"].update(project={"id": p["id"], "name": p["name"]}, job={"id": j["id"], "status": j["status"]})
    events = t.fetch("""SELECT ts, event_type, status, raw_status, message FROM job_events WHERE job_id = $1
                        ORDER BY id DESC LIMIT 15""", j["id"])[::-1]
    attempts = t.fetch("""SELECT attempt, trigger_kind, outcome, error_code, finished_at FROM result_collection_attempts
                          WHERE job_id = $1 ORDER BY attempt""", j["id"])
    exp = t.fetchone("SELECT id, name FROM experiments WHERE id = $1", j["experiment_id"]) if j["experiment_id"] else None
    code = j["error_code"] or {"timed_out": "timeout", "cancelled": "cancelled"}.get(j["status"])
    m = _mapping(t, code)
    if j["status"] == "succeeded":
        r.d.update(title="This run succeeded", summary="There is nothing to diagnose: results were stored.")
    elif j["status"] not in ("failed", "cancelled", "timed_out", "unknown"):
        r.d.update(title=f"Run is {j['status']}", confidence="partial",
                   summary="The run is still active; a diagnosis is only possible once it reaches a final state.")
    elif m:
        r.d.update(title=m["title"], summary=m["explanation_template"])
    else:
        r.d.update(title=f"Run {j['status']}", confidence="partial",
                   summary=f"The error code {code or '(none)'} is not in the Q-Studio error catalogue. {NOT_ENOUGH}")
    for label, val in (("Status", j["status"]), ("Error code", j["error_code"]), ("Error message", j["error_message"]),
                       ("Provider / backend", f"{j['provider_id']} / {j['backend']}"), ("Hardware run", "yes" if hw else "no"),
                       ("Worker", j["worker_id"]), ("Attempts", j["attempts"]),
                       ("Cancellation requested", "yes" if j["cancel_requested_at"] else "no"),
                       ("Result retrieval state", j.get("result_state")), ("Provider raw status", j.get("raw_status")),
                       ("Provider job id", j.get("provider_job_id")), ("Circuit hash", j["circuit_hash"]),
                       ("Source hash", j["source_hash"]), ("Seed", j["seed"]), ("Shots", j["shots"]),
                       ("Timeout (s)", j["timeout_seconds"]), ("Runtime (ms)", round(j["runtime_ms"], 1) if j["runtime_ms"] else None),
                       ("Submitted", j["created_at"]), ("Finished", j["finished_at"]),
                       ("Experiment", exp["name"] if exp else None)):
        if val is not None and val != "":
            r.fact(label, val, "job_record")
    if j.get("resources"):
        res = {k: v for k, v in (j["resources"] or {}).items() if k in ("cpu_seconds", "max_rss_kb", "wall_ms", "exit_code", "sandbox")}
        if res:
            r.fact("Resources used", ", ".join(f"{k}={v}" for k, v in res.items()), "job_record")
    r.section("Timeline (latest events)", [{"label": str(e["ts"]), "value": e["event_type"], "status": e["status"],
                                            "raw_status": e["raw_status"], "message": e["message"]} for e in events],
              "job_timeline")
    r.source("job_timeline", f"job {str(j['id'])[:8]}", href)
    if attempts:
        r.section("Result collection attempts", [{"label": f"attempt {a['attempt']} ({a['trigger_kind']})",
                                                  "value": a["outcome"], "message": a["error_code"]} for a in attempts],
                  "job_timeline")
    if m and j["status"] != "succeeded":
        policy = m["retry_policy"]
        charge = m["may_incur_provider_charge"] if hw else "no"
        if not hw and policy == "check_provider_first":
            policy = "safe_rerun"
        r.fact("Is retrying safe?", RETRY_TEXT[policy], "mapping")
        r.fact("Could retrying create a provider charge?", CHARGE_TEXT[charge] if hw else "No: this was a local run.", "mapping")
        if m["not_verified"]:
            r.d["limitations"].append("Not verified by Q-Studio: " + m["not_verified"])
        r.source("mapping", f"error {m['error_code']}")
        related = [m["document_slug"], "job-statuses", "job-timeline"]
    else:
        related = ["job-statuses", "job-timeline"]
    if hw:
        r.d["warnings"].append("Q-Studio never retries or resubmits hardware jobs automatically. Re-running creates a new "
                               "provider job that requires your explicit confirmation.")
        if j.get("result_state") == "retrieval_failed":
            r.action("manual", "Retry result retrieval (on the run page)", href, manual=True,
                     note="Re-reads results only; the circuit is not resubmitted.")
        related.append("hardware-cost-notice")
    r.d["limitations"].append("Q-Studio did not inspect worker hosts or provider-side logs; only stored job data was used.")
    r.action("open", "Open run timeline", href)
    if exp:
        r.action("open", "Open experiment", f"/app/projects/{p['id']}/experiments")
    r.d["related_articles"] = brief(t, related)


# ------------------------------------------------------------------ results
def _wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return 0.0, 0.0
    ph = k / n
    den = 1 + z * z / n
    c = (ph + z * z / (2 * n)) / den
    h = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / den
    return max(0.0, c - h), min(1.0, c + h)


def explain_result(t: Tx, user_id, b: dict, r: Response) -> None:
    from ..routes.jobs import load_result
    if not b.get("job_id"):
        r.d.update(confidence="unavailable", title="Select a run", summary="Open a run with results first.")
        r.d["unsupported_reason"] = "no_context"
        return
    j, p = load_job(t, user_id, b["job_id"])
    href = _job_link(j)
    r.d["context"].update(project={"id": p["id"], "name": p["name"]}, job={"id": j["id"]})
    payload = load_result(t, j["id"]) if j["status"] == "succeeded" else None
    if not payload:
        r.d.update(confidence="unavailable", title="No stored result",
                   summary=f"This run is {j['status']} and has no stored result. {NOT_ENOUGH}")
        r.action("intent", "Diagnose this run", None, note="DIAGNOSE_JOB")
        return
    res = payload.get("result") or {}
    hw = res.get("schema") == "qstudio.result/1"
    r.source("result", f"result of run {str(j['id'])[:8]}", href)
    if payload.get("native"):
        r.d.update(title="Native execution output", summary="The program ran natively; its output is in the logs. "
                   "Q-Studio does not infer circuits, counts or states from native programs.", confidence="partial")
        return
    kind = ("hardware counts" if hw and res.get("source") == "hardware" else "provider simulator" if hw
            else "noisy simulation (synthetic noise)" if res.get("noise") else "ideal simulation")
    counts = res.get("counts") or {}
    shots = sum(counts.values()) if counts else 0
    r.d.update(title=f"Results: {kind}", summary=(f"{len(counts)} distinct outcomes from {shots} shots." if counts else
                                                   "No sampled counts are stored for this run."))
    for label, val in (("Result type", kind), ("Backend", f"{j['provider_id']} / {j['backend']}"),
                       ("Shots requested", j["shots"]), ("Shots observed", shots or None), ("Seed", res.get("seed")),
                       ("Runtime (ms)", round(res["runtime_ms"], 2) if isinstance(res.get("runtime_ms"), (int, float)) else None),
                       ("Circuit hash", j["circuit_hash"]),
                       ("Conversion fidelity", ((j["spec"] or {}).get("conversion") or {}).get("fidelity")),
                       ("Bit order", "classical bit 0 is the right-most character")):
        if val is not None:
            r.fact(label, val, "result" if label not in ("Circuit hash", "Conversion fidelity") else "job_record")
    if counts:
        top = sorted(counts.items(), key=lambda kv: -kv[1])[:8]
        rows = []
        for k, v in top:
            lo, hi = _wilson(v, shots)
            exact = (res.get("probabilities") or {}).get(k)
            rows.append({"label": k, "value": v, "frequency": round(v / shots, 6),
                         "ci95": [round(lo, 4), round(hi, 4)], "exact_probability": exact})
        r.section("Most frequent outcomes", rows, "result",
                  "Frequency = count / shots with a 95% Wilson score interval. Differences inside the intervals may be "
                  "sampling noise.")
    if res.get("provider_probabilities"):
        r.fact("Provider-reported probabilities", f"{len(res['provider_probabilities'])} outcomes (not converted to counts)", "result")
    has_sv, has_dm = bool(res.get("statevector")), bool(res.get("density_matrix"))
    r.fact("Exact probabilities", "present (from the simulator state)" if res.get("probabilities") else "not available",
           "result" if res.get("probabilities") else "unavailable")
    r.fact("Statevector", "present (simulator)" if has_sv else "not available for this run", "result" if has_sv else "unavailable")
    r.fact("Density matrix", "present (simulator)" if has_dm else "not available for this run", "result" if has_dm else "unavailable")
    if hw:
        r.d["limitations"].append("Hardware runs return measurement outcomes only. Q-Studio does not infer a quantum "
                                  "state, state fidelity or Bloch vectors from counts.")
    if res.get("noise"):
        r.d["limitations"].append("Noise channels are synthetic and not calibrated to any real device.")
    for w in (res.get("warnings") or [])[:10]:
        if isinstance(w, dict) and w.get("message"):
            r.d["warnings"].append(w["message"])
    r.action("open", "Open run", href)
    r.action("intent", "Export help", None, note="EXPORT_HELP")
    r.d["related_articles"] = brief(t, ["result-interpretation", "shot-statistics"]
                                    + (["statevector-limitations"] if not has_sv else []) + ["export-formats"])


# ------------------------------------------------------------------ comparison
def compare_runs(t: Tx, user_id, b: dict, r: Response) -> None:
    from ..routes.jobs import comparison_report
    ids = [str(_uuid(x, "Job")) for x in (b.get("job_ids") or [])][:6]
    if len(ids) < 2 and b.get("experiment_id"):
        e = t.fetchone("SELECT id, project_id, name FROM experiments WHERE id = $1", _uuid(b["experiment_id"], "Experiment"))
        if not e:
            raise not_found("Experiment")
        require_project(t, user_id, e["project_id"])
        ids = [str(x["id"]) for x in t.fetch("""SELECT id FROM execution_jobs WHERE experiment_id = $1
                                               ORDER BY created_at DESC LIMIT 6""", e["id"])]
        r.d["context"]["experiment"] = {"id": e["id"], "name": e["name"]}
    if len(ids) < 2:
        r.d.update(confidence="unavailable", title="Select at least two runs",
                   summary="Tick two to six runs in a project's Runs tab or an experiment, then compare.")
        r.d["unsupported_reason"] = "no_context"
        return
    rep = comparison_report(t, user_id, ids)
    r.d.update(title=f"Comparison of {len(rep['jobs'])} runs",
               summary="Values are shown only where they exist; no run is ranked or labelled a winner.")
    r.section("Runs", [{"label": str(x["job_id"])[:8], "experiment": x["experiment_name"], "status": x["status"],
                        "class": x["run_class_label"], "backend": f"{x['provider_id']} / {x['backend']}",
                        "shots": x["shots"], "shots_observed": x["shots_observed"], "seed": x["seed"],
                        "circuit_hash": (x["circuit_hash"] or "")[:19], "source_hash": (x["source_hash"] or "")[:19] or None,
                        "parameters": x["parameter_bindings"] or None, "created_at": x["created_at"],
                        "runtime_ms": x["runtime_ms"], "fidelity": x["conversion_fidelity"],
                        "estimate": (f"{x['estimate']['amount']} {x['estimate']['currency']} (estimate)"
                                     if x["estimate"] and x["estimate"]["amount"] is not None else None),
                        "result": x["distribution_source"] if x["available"] else "no stored result",
                        "raw_or_derived": "raw" if x["run_class"] != "hardware_mitigated" else "mitigated (derived)",
                        "warnings": x["warnings"] or None} for x in rep["jobs"]], "job_record")
    r.section("Distribution distances", [{"label": f"{str(pr['a'])[:8]} ↔ {str(pr['b'])[:8]}",
                                          "value": (f"TVD {pr['total_variation_distance']:.5f} · Hellinger fidelity "
                                                    f"{pr['hellinger_fidelity']:.5f}" if pr["valid"] else "not computed"),
                                          "reason": pr["reason"], "note": pr.get("sampling_note")} for pr in rep["pairs"]],
              "result", rep["methodology"])
    if rep["not_included"]:
        r.d["limitations"].append("Run classes not present in this comparison: " + ", ".join(rep["not_included"]) + ".")
    for x in rep["jobs"]:
        r.source("job_record", f"run {str(x['job_id'])[:8]}")
    r.action("open", "Open comparison report", "/app/compare?jobs=" + ",".join(str(x["job_id"]) for x in rep["jobs"]))
    r.d["related_articles"] = brief(t, ["comparing-runs", "shot-statistics", "reproducibility-metadata"])


# ------------------------------------------------------------------ backend compatibility
def check_compatibility(t: Tx, user_id, b: dict, r: Response, query: str) -> None:
    from qstudio_quantum.providers import ProviderError, get_adapter, provider_catalogue
    from ..services.billing import org_plan
    from ..services.costs import compute_estimate
    provider = b.get("provider_id")
    if not provider:
        for w, pid in PROVIDER_WORDS.items():
            if re.search(rf"\b{w}\b", query.lower()):
                provider = pid
                break
    circuit = None
    p = None
    if b.get("circuit_id"):
        row, p = load_circuit(t, user_id, b["circuit_id"])
        circuit = Circuit.from_dict(row["qsir"])
        r.d["context"].update(circuit={"id": row["id"], "name": row["name"]})
    elif b.get("job_id"):
        j, p = load_job(t, user_id, b["job_id"])
        if (j["spec"] or {}).get("circuit"):
            circuit = Circuit.from_dict(j["spec"]["circuit"])
        r.d["context"].update(job={"id": j["id"]})
    cat = {x["id"]: x for x in provider_catalogue()}
    if not provider:
        rows = [{"label": x["name"], "value": x["support"], "note": x["status_note"], "source": "capability"} for x in cat.values()]
        r.d.update(title="Provider support overview", summary="Choose a provider (and backend) to check a specific circuit.")
        r.section("Providers", rows, "capability")
        r.source("capability", "provider catalogue")
        r.d["related_articles"] = brief(t, ["provider-local-simulator", "provider-ibm-quantum", "provider-amazon-braket",
                                            "provider-catalogue-unsupported"])
        return
    info = cat.get(provider)
    if not info:
        r.d.update(confidence="unavailable", title="Unknown provider", summary=NOT_ENOUGH)
        return
    caps = info["capabilities"]
    r.source("capability", f"{provider} adapter")
    backend = b.get("backend")
    r.d.update(title=f"Compatibility: {info['name']}" + (f" / {backend}" if backend else ""))
    for label, val in (("Support level", info["support"]), ("Verified against a live account", "yes" if info["verified_live"] else "no"),
                       ("Hardware provider", "yes" if info["hardware"] else "no (simulator)"),
                       ("Input formats", ", ".join(caps["program_types"]) or "none"),
                       ("Mid-circuit measurement", {True: "supported", False: "not supported", None: "unknown"}[caps["mid_circuit_measurement"]]),
                       ("Noise models", {True: "supported", False: "not supported", None: "unknown"}[caps["noise_models"]]),
                       ("Cancellation", {True: "supported", False: "not supported", None: "unknown"}[caps["cancellation"]]),
                       ("Cost estimate source", caps.get("cost_estimate_source")),
                       ("Credential required", "yes" if info["credential_fields"] else "no")):
        r.fact(label, val, "capability")
    reasons, unknown = [], []
    snap = None
    if backend and b.get("credential_id") and p is not None:
        cred = t.fetchone("SELECT id, workspace_id, provider_id FROM provider_credentials WHERE id = $1 AND revoked_at IS NULL",
                          _uuid(b["credential_id"], "Provider connection"))
        if not cred or cred["provider_id"] != provider:
            raise not_found("Provider connection")
        snap = t.fetchone("""SELECT data, retrieved_at FROM provider_backend_snapshots WHERE credential_id = $1
                             AND backend_id = $2 AND kind = 'discovery' ORDER BY retrieved_at DESC LIMIT 1""", cred["id"], backend)
    if snap:
        d = snap["data"]
        r.source("snapshot", f"{backend} snapshot {snap['retrieved_at']:%Y-%m-%d %H:%M}")
        for label, key in (("Backend type", "simulator"), ("Backend status", "status"), ("Qubits", "num_qubits"),
                           ("Queue length", "queue_length"), ("Max shots", "max_shots")):
            if d.get(key) is not None:
                r.fact(label, ("provider simulator" if d[key] else "QPU") if key == "simulator" else d[key], "snapshot")
        if d.get("native_gates"):
            r.fact("Native gates", ", ".join(d["native_gates"]), "snapshot")
    elif backend and info["hardware"]:
        unknown.append("No stored backend snapshot: qubit count, status and shot range are unknown. Refresh the backend in "
                       "Hardware & providers.")
    if circuit is not None:
        m = circuit_metrics(circuit)
        r.fact("Circuit qubits", m["num_qubits"], "qsir")
        r.source("qsir", "selected circuit")
        if provider == "qstudio_local":
            from qstudio_quantum.simulator import MAX_DENSITY_QUBITS, MAX_STATEVECTOR_QUBITS
            lim = MAX_DENSITY_QUBITS if backend == "density_matrix" else MAX_STATEVECTOR_QUBITS
            if m["num_qubits"] > lim:
                reasons.append(f"{m['num_qubits']} qubits exceed the {backend or 'statevector'} limit of {lim}.")
        else:
            if is_dynamic(circuit) and caps["mid_circuit_measurement"] is not True:
                reasons.append("The circuit is dynamic (mid-circuit measurement, reset or feed-forward); this adapter "
                               "accepts terminal measurements only.")
            if not m["measurements"]:
                reasons.append("The circuit has no measurements; hardware returns measurement outcomes only.")
            if free_symbols_any(circuit):
                reasons.append("Unbound parameter symbols must be bound before submission.")
            if snap and snap["data"].get("num_qubits") and m["num_qubits"] > snap["data"]["num_qubits"]:
                reasons.append(f"The circuit uses {m['num_qubits']} qubits; the backend reports {snap['data']['num_qubits']}.")
            if snap and snap["data"].get("native_gates"):
                r.d["limitations"].append("Gates outside the native set are transpiled by the provider SDK; Q-Studio does "
                                          "not verify transpilation results in advance.")
    else:
        unknown.append("No circuit selected: only provider-level capabilities were checked.")
    if info["hardware"] and p is not None:
        ws = t.fetchone("SELECT organisation_id FROM workspaces WHERE id = $1", p["workspace_id"])
        plan = org_plan(t, ws["organisation_id"])
        if not plan["entitlements"].get("hardware_jobs"):
            reasons.append(f"Your plan ({plan['plan_name']}) does not include hardware jobs.")
        else:
            r.fact("Plan includes hardware jobs", "yes", "plan")
        if "job.hardware" not in p["my_permissions"]:
            reasons.append("Your role cannot submit hardware jobs.")
        if backend:
            est = compute_estimate(t, p["workspace_id"], provider, backend, int(b.get("shots") or 1000))
            r.fact("Cost estimate available", "yes (" + est["basis"].replace("_", " ") + ")" if est["amount"] is not None
                   else "no — " + est["details"].get("reason", ""), "capability")
    if info["support"] == "unsupported":
        reasons.append(f"{info['name']} has no adapter in this build.")
    if reasons:
        r.d.update(summary="This circuit cannot run on the selected target for the verified reasons below.",
                   confidence="verified")
        r.section("Why it cannot run", [{"label": x, "value": "", "source": "unsupported"} for x in reasons], "unsupported")
    elif unknown:
        r.d.update(summary="No blocking incompatibility was found, but some properties could not be verified.",
                   confidence="partial")
    else:
        r.d.update(summary="No incompatibility found in the verified capability data.")
    for u in unknown:
        r.d["limitations"].append(u)
    r.d["related_articles"] = brief(t, [{"ibm_quantum": "provider-ibm-quantum", "amazon_braket": "provider-amazon-braket",
                                         "qstudio_local": "provider-local-simulator"}.get(provider, "provider-catalogue-unsupported"),
                                        "provider-connections", "hardware-cost-notice"])
    r.action("open", "Open Hardware & providers", "/app/hardware")
    _ = ProviderError, get_adapter


def free_symbols_any(c: Circuit) -> bool:
    return any(free_symbols(pv) - set((c.parameters or {}).keys()) for op in c.operations for pv in op.params)


# ------------------------------------------------------------------ templates & docs
def find_templates(t: Tx, b: dict, r: Response, query: str) -> None:
    from qstudio_quantum.algorithms import LIBRARY
    q = query.lower()
    hits = []
    for a in LIBRARY.values():
        words = {a.id, a.id.replace("_", " "), a.name.lower(), a.category.lower()}
        if not q or any(w in q for w in words) or any(tok in a.name.lower() for tok in re.findall(r"[a-z]{4,}", q)):
            hits.append(a)
    if not hits:
        hits = list(LIBRARY.values())
    r.d.update(title="Algorithm templates", summary=f"{len(hits)} supported template(s) from the Algorithm library.")
    r.section("Templates", [{"label": a.name, "value": a.summary, "category": a.category,
                             "inputs": ", ".join(p.name for p in a.params), "variational": bool(a.variational),
                             "limitations": "; ".join(a.limitations) or a.scope, "href": f"/app/algorithms/{a.id}",
                             "article": "algorithm-" + a.id.replace("_", "-")} for a in hits], "docs",
              "Templates run on the local simulator. Q-Studio does not generate new algorithms or code from free text.")
    r.source("docs", "Algorithm library")
    r.d["related_articles"] = brief(t, ["algorithm-" + a.id.replace("_", "-") for a in hits[:5]] + ["noise-studies"])
    r.action("open", "Open the Algorithm library", "/app/algorithms")


def docs_answer(t: Tx, r: Response, query: str, intent: str, admin: bool) -> bool:
    cats = DOC_CATEGORY.get(intent)
    res = search(t, query, categories=cats, limit=6, admin=admin)
    if not res["results"] and cats:
        res = search(t, query, limit=6, admin=admin)
    if not res["results"]:
        return False
    top = res["results"][0]
    r.d.update(title=top["title"], summary=top["summary"], confidence="partial" if res["fallback"] else "verified")
    r.d["search"] = {k: v for k, v in res.items() if k != "query"}
    r.d["related_articles"] = [{"slug": x["slug"], "title": x["title"], "summary": x["summary"], "category": x["category"]}
                               for x in res["results"][1:]]
    r.source("docs", top["source_path"], f"/app/copilot?article={top['slug']}")
    r.action("article", "Open article", f"/app/copilot?article={top['slug']}")
    if res["fallback"]:
        r.d["limitations"].append("No article matched every word; showing partial matches.")
    return True


def unknown(r: Response) -> None:
    r.d.update(intent="UNKNOWN", confidence="unsupported", title="No verified answer",
               summary="I can help with verified Q-Studio knowledge only. " + NOT_ENOUGH)
    r.d["unsupported_reason"] = "unrecognised_request"
    for s in UNKNOWN_HELP:
        r.action("suggestion", s)


# ------------------------------------------------------------------ entry point
def resolve(t: Tx, user_id, body: dict, admin: bool = False) -> dict:
    query = normalise(body.get("query"))
    known_err = {x["error_code"] for x in t.fetch("SELECT error_code FROM knowledge_job_error_mappings WHERE active")}
    known_diag = {x["code"] for x in _diag_rules()}
    intent, extra = detect(query, body.get("intent"), known_err, known_diag, set(GATES))
    r = Response(intent)
    if intent == "EXPLAIN_CIRCUIT":
        explain_circuit(t, user_id, body, r)
    elif intent == "EXPLAIN_GATE":
        if body.get("selected_gate_index") is not None and (body.get("circuit_id") or body.get("job_id")):
            explain_circuit(t, user_id, body, r, gate_only=int(body["selected_gate_index"]))
        elif extra.get("gate") and extra["gate"] in GATES:
            g = GATES[extra["gate"]]
            r.d.update(title=f"{g.label} gate ({g.name})", summary=g.description)
            r.fact("Qubits", g.num_qubits if g.num_qubits > 0 else "any", "gate_registry")
            r.fact("Parameters", ", ".join(g.param_names) or "none", "gate_registry")
            r.fact("Controls", g.num_controls, "gate_registry")
            r.fact("Clifford", "yes" if g.clifford else "no", "gate_registry")
            r.source("gate_registry", f"gate {g.name}")
            r.d["related_articles"] = brief(t, [GATE_ARTICLE.get(g.name, "controlled-gates")])
        else:
            r.d.update(confidence="unavailable", title="Select a gate",
                       summary="Select an operation in a circuit, or name a gate from the gate registry.")
            r.d["unsupported_reason"] = "no_context"
    elif intent == "EXPLAIN_DIAGNOSTIC":
        explain_diagnostic(t, user_id, body, r, extra.get("diagnostic_code"))
        if r.d["unsupported_reason"] == "no_context" and query and docs_answer(t, r, query, intent, admin):
            r.d["unsupported_reason"] = None
    elif intent == "DIAGNOSE_JOB":
        diagnose_job(t, user_id, body, r, extra.get("error_code"))
    elif intent == "EXPLAIN_RESULT":
        explain_result(t, user_id, body, r)
    elif intent == "COMPARE_RUNS":
        compare_runs(t, user_id, body, r)
    elif intent == "CHECK_BACKEND_COMPATIBILITY":
        check_compatibility(t, user_id, body, r, query)
    elif intent == "FIND_ALGORITHM_TEMPLATE":
        find_templates(t, body, r, query)
    elif intent == "UNKNOWN" and not query:
        unknown(r)
    else:
        if not docs_answer(t, r, query, intent, admin):
            unknown(r)
    return r.out()
