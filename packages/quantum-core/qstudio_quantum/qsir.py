"""QSIR — the Q-Studio Intermediate Representation for gate-model circuits.

Design rules (see docs/QUANTUM_ENGINE.md):

* Qubits and classical bits are flat, zero-indexed.  Registers are kept as
  named slices so framework code can be regenerated faithfully.
* Bit ordering is explicit: ``bit_order = "little"`` means classical bit 0 is
  the right-most character of a result bitstring (Qiskit/OpenQASM convention).
* Parameters are either numbers or symbolic expressions (``"theta/2"``,
  ``"pi/4"``) evaluated by a restricted arithmetic evaluator — never ``eval``.
* Every operation has a stable id; the canonical JSON form (sorted keys,
  fixed float formatting) is hashed with SHA-256 for provenance.
* Constructs that cannot be represented are kept as ``opaque`` entries in
  metadata together with the source location — they are never dropped silently.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import operator
from dataclasses import asdict, dataclass, field
from typing import Any

from .gates import GATES

SCHEMA_VERSION = 1
FIDELITY_LEVELS = ("exact", "equivalent", "approximate", "partial", "unsupported")


class QSIRError(ValueError):
    """Raised when a circuit is structurally or scientifically invalid."""

    def __init__(self, message: str, op_id: str | None = None):
        super().__init__(message)
        self.op_id = op_id


@dataclass
class Register:
    name: str
    kind: str  # "qubit" | "clbit"
    start: int
    size: int


@dataclass
class Condition:
    clbits: list[int]
    value: int


@dataclass
class Operation:
    gate: str
    qubits: list[int]
    clbits: list[int] = field(default_factory=list)
    params: list[Any] = field(default_factory=list)
    id: str = ""
    condition: Condition | None = None
    label: str | None = None
    source_line: int | None = None


@dataclass
class Circuit:
    num_qubits: int
    num_clbits: int = 0
    operations: list[Operation] = field(default_factory=list)
    name: str = "circuit"
    registers: list[Register] = field(default_factory=list)
    parameters: dict[str, float] = field(default_factory=dict)
    bit_order: str = "little"
    metadata: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------ build
    def _next_id(self) -> str:
        used = {o.id for o in self.operations}
        i = len(self.operations) + 1
        while f"op{i}" in used:
            i += 1
        return f"op{i}"

    def add(self, gate: str, qubits: list[int], params: list[Any] | None = None,
            clbits: list[int] | None = None, condition: Condition | None = None,
            source_line: int | None = None, label: str | None = None) -> Operation:
        op = Operation(gate=gate, qubits=list(qubits), clbits=list(clbits or []),
                       params=list(params or []), condition=condition,
                       source_line=source_line, label=label)
        op.id = self._next_id()
        self.operations.append(op)
        return op

    def measure_all(self) -> None:
        if self.num_clbits < self.num_qubits:
            start = self.num_clbits
            self.registers.append(Register("meas", "clbit", start, self.num_qubits))
            self.num_clbits += self.num_qubits
            base = start
        else:
            base = 0
        for q in range(self.num_qubits):
            self.add("measure", [q], clbits=[base + q])

    # ------------------------------------------------------------ serialise
    def to_dict(self) -> dict[str, Any]:
        d = {
            "schema": "qsir",
            "version": SCHEMA_VERSION,
            "name": self.name,
            "num_qubits": self.num_qubits,
            "num_clbits": self.num_clbits,
            "bit_order": self.bit_order,
            "registers": [asdict(r) for r in self.registers],
            "parameters": dict(self.parameters),
            "operations": [],
            "metadata": self.metadata,
        }
        for o in self.operations:
            od: dict[str, Any] = {"id": o.id, "gate": o.gate, "qubits": o.qubits}
            if o.clbits:
                od["clbits"] = o.clbits
            if o.params:
                od["params"] = o.params
            if o.condition is not None:
                od["condition"] = {"clbits": o.condition.clbits, "value": o.condition.value}
            if o.label:
                od["label"] = o.label
            if o.source_line is not None:
                od["source_line"] = o.source_line
            d["operations"].append(od)
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Circuit":
        if d.get("schema", "qsir") != "qsir":
            raise QSIRError("Not a QSIR document")
        version = int(d.get("version", SCHEMA_VERSION))
        if version > SCHEMA_VERSION:
            raise QSIRError(f"QSIR version {version} is newer than supported {SCHEMA_VERSION}")
        try:
            c = cls(
                num_qubits=int(d["num_qubits"]),
                num_clbits=int(d.get("num_clbits", 0)),
                name=str(d.get("name", "circuit")),
                registers=[Register(**r) for r in d.get("registers", [])],
                parameters={str(k): float(v) for k, v in (d.get("parameters") or {}).items()},
                bit_order=d.get("bit_order", "little"),
                metadata=dict(d.get("metadata") or {}),
            )
            for i, od in enumerate(d.get("operations", [])):
                cond = od.get("condition")
                c.operations.append(Operation(
                    gate=str(od["gate"]).lower(),
                    qubits=[int(q) for q in od.get("qubits", [])],
                    clbits=[int(b) for b in od.get("clbits", [])],
                    params=list(od.get("params", [])),
                    id=str(od.get("id") or f"op{i + 1}"),
                    condition=Condition([int(b) for b in cond["clbits"]], int(cond["value"])) if cond else None,
                    label=od.get("label"),
                    source_line=od.get("source_line"),
                ))
        except (KeyError, TypeError, ValueError) as exc:
            raise QSIRError(f"Malformed QSIR document: {exc}") from exc
        return c

    def canonical_json(self) -> str:
        d = self.to_dict()
        d.pop("metadata", None)  # provenance metadata does not change semantics
        for o in d["operations"]:
            o.pop("source_line", None)
            o["params"] = [_canon_param(p) for p in o.get("params", [])]
        return json.dumps(d, sort_keys=True, separators=(",", ":"))

    def content_hash(self) -> str:
        return "sha256:" + hashlib.sha256(self.canonical_json().encode()).hexdigest()

    def copy(self) -> "Circuit":
        return Circuit.from_dict(json.loads(json.dumps(self.to_dict())))


def _canon_param(p: Any) -> Any:
    if isinstance(p, (int, float)):
        return float(f"{float(p):.12g}")
    return str(p).replace(" ", "")


# --------------------------------------------------------------- expressions
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod}
_FUNCS = {"sin": math.sin, "cos": math.cos, "tan": math.tan, "sqrt": math.sqrt,
          "exp": math.exp, "log": math.log, "asin": math.asin, "acos": math.acos,
          "atan": math.atan, "arcsin": math.asin, "arccos": math.acos, "arctan": math.atan}
_CONSTS = {"pi": math.pi, "π": math.pi, "tau": math.tau, "e": math.e}


def eval_param(expr: Any, bindings: dict[str, float] | None = None) -> float:
    """Evaluate a numeric parameter or a restricted arithmetic expression."""
    if isinstance(expr, bool):
        raise QSIRError("Boolean is not a valid gate parameter")
    if isinstance(expr, (int, float)):
        v = float(expr)
    else:
        text = str(expr).strip().replace("np.", "").replace("math.", "").replace("numpy.", "")
        if len(text) > 200:
            raise QSIRError("Parameter expression too long")
        try:
            tree = ast.parse(text, mode="eval")
        except SyntaxError as exc:
            raise QSIRError(f"Invalid parameter expression '{expr}'") from exc
        v = float(_eval_node(tree.body, bindings or {}))
    if not math.isfinite(v):
        raise QSIRError(f"Parameter '{expr}' is not finite")
    return v


def _eval_node(node: ast.AST, b: dict[str, float]) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        return _BIN[type(node.op)](_eval_node(node.left, b), _eval_node(node.right, b))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _eval_node(node.operand, b)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.Name):
        if node.id in b:
            return float(b[node.id])
        if node.id in _CONSTS:
            return _CONSTS[node.id]
        raise QSIRError(f"Unbound parameter '{node.id}'")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and len(node.args) == 1:
        return _FUNCS[node.func.id](_eval_node(node.args[0], b))
    raise QSIRError("Unsupported construct in parameter expression")


def free_symbols(expr: Any) -> set[str]:
    if isinstance(expr, (int, float)):
        return set()
    try:
        tree = ast.parse(str(expr).replace("np.", "").replace("math.", ""), mode="eval")
    except SyntaxError:
        return set()
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    return names - set(_CONSTS) - set(_FUNCS)


# ---------------------------------------------------------------- validation
def validate(c: Circuit, *, require_bound: bool = False) -> list[dict[str, Any]]:
    """Validate a circuit.  Raises QSIRError on the first hard error.

    Returns a list of non-fatal warnings (dicts with ``op_id`` and ``message``).
    """
    warnings: list[dict[str, Any]] = []
    if c.num_qubits < 1:
        raise QSIRError("A circuit needs at least one qubit")
    if c.num_qubits > 64 or c.num_clbits > 256:
        raise QSIRError("Circuit exceeds structural limits (64 qubits / 256 classical bits)")
    if c.num_clbits < 0:
        raise QSIRError("Negative classical bit count")
    if c.bit_order not in ("little", "big"):
        raise QSIRError("bit_order must be 'little' or 'big'")
    ids: set[str] = set()
    for op in c.operations:
        if op.id in ids:
            raise QSIRError(f"Duplicate operation id '{op.id}'", op.id)
        ids.add(op.id)
        spec = GATES.get(op.gate)
        if spec is None:
            raise QSIRError(f"Unknown gate '{op.gate}'", op.id)
        if op.gate == "barrier":
            if not op.qubits:
                op.qubits = list(range(c.num_qubits))
        elif len(op.qubits) != spec.num_qubits:
            raise QSIRError(f"Gate '{op.gate}' acts on {spec.num_qubits} qubit(s) but {len(op.qubits)} given", op.id)
        for q in op.qubits:
            if not (0 <= q < c.num_qubits):
                raise QSIRError(f"Qubit index {q} out of range for '{op.gate}'", op.id)
        if len(set(op.qubits)) != len(op.qubits):
            raise QSIRError(f"Gate '{op.gate}' uses the same qubit more than once (control and target must differ)", op.id)
        if len(op.params) != spec.num_params:
            raise QSIRError(f"Gate '{op.gate}' expects {spec.num_params} parameter(s), got {len(op.params)}", op.id)
        for p in op.params:
            syms = free_symbols(p)
            unbound = syms - set(c.parameters)
            if unbound and require_bound:
                raise QSIRError(f"Unbound parameter(s) {sorted(unbound)} in '{op.gate}'", op.id)
            if unbound:
                warnings.append({"op_id": op.id, "message": f"Symbolic parameter(s) {sorted(unbound)} need values before execution"})
            else:
                eval_param(p, c.parameters)
        if op.gate == "measure":
            if len(op.clbits) != 1:
                raise QSIRError("A measurement writes exactly one classical bit", op.id)
            if not (0 <= op.clbits[0] < c.num_clbits):
                raise QSIRError(f"Classical bit {op.clbits[0]} out of range", op.id)
        elif op.clbits:
            raise QSIRError(f"Gate '{op.gate}' does not write classical bits", op.id)
        if op.condition is not None:
            if op.gate in ("barrier",):
                raise QSIRError("Barriers cannot be classically conditioned", op.id)
            for b in op.condition.clbits:
                if not (0 <= b < c.num_clbits):
                    raise QSIRError(f"Condition references classical bit {b} which does not exist", op.id)
            if not (0 <= op.condition.value < 2 ** len(op.condition.clbits)):
                raise QSIRError("Condition value does not fit in the referenced classical bits", op.id)
    for r in c.registers:
        limit = c.num_qubits if r.kind == "qubit" else c.num_clbits
        if r.start < 0 or r.start + r.size > limit:
            raise QSIRError(f"Register '{r.name}' exceeds the circuit size")
    return warnings


def is_dynamic(c: Circuit) -> bool:
    """True when results depend on mid-circuit measurement, reset or feed-forward."""
    measured: set[int] = set()
    for op in c.operations:
        if op.condition is not None or op.gate == "reset":
            return True
        if op.gate == "measure":
            measured.add(op.qubits[0])
        elif op.gate != "barrier" and measured.intersection(op.qubits):
            return True
    return False


def circuit_metrics(c: Circuit) -> dict[str, Any]:
    """Depth, gate counts and simple resource estimates."""
    level = [0] * c.num_qubits
    clevel = [0] * max(c.num_clbits, 1)
    counts: dict[str, int] = {}
    two_q = multi_q = t_count = 0
    for op in c.operations:
        counts[op.gate] = counts.get(op.gate, 0) + 1
        if op.gate == "barrier":
            m = max((level[q] for q in op.qubits), default=0)
            for q in op.qubits:
                level[q] = m
            continue
        involved = [level[q] for q in op.qubits]
        cl = [clevel[b] for b in (op.clbits + (op.condition.clbits if op.condition else []))]
        d = max(involved + cl) + 1
        for q in op.qubits:
            level[q] = d
        for b in op.clbits + (op.condition.clbits if op.condition else []):
            clevel[b] = d
        if len(op.qubits) == 2:
            two_q += 1
        if len(op.qubits) >= 3:
            multi_q += 1
        if op.gate in ("t", "tdg"):
            t_count += 1
    return {
        "num_qubits": c.num_qubits,
        "num_clbits": c.num_clbits,
        "depth": max(level + clevel) if c.operations else 0,
        "size": sum(v for k, v in counts.items() if k != "barrier"),
        "gate_counts": counts,
        "two_qubit_gates": two_q,
        "multi_qubit_gates": multi_q,
        "t_count": t_count,
        "measurements": counts.get("measure", 0),
        "dynamic": is_dynamic(c),
        "statevector_memory_bytes": 16 * (2 ** c.num_qubits),
        "density_matrix_memory_bytes": 16 * (4 ** c.num_qubits),
    }


def layers(c: Circuit) -> list[list[str]]:
    """Group operation ids into ASAP layers (used by the circuit renderer)."""
    level = [0] * c.num_qubits
    clevel = [0] * max(c.num_clbits, 1)
    out: list[list[str]] = []
    for op in c.operations:
        qs = op.qubits or list(range(c.num_qubits))
        lo, hi = min(qs), (c.num_qubits - 1 if op.gate == "measure" else max(qs))
        span = range(lo, hi + 1)  # controls / measurement wires draw vertical lines: reserve the span
        cbits = op.clbits + (op.condition.clbits if op.condition else [])
        d = max([level[q] for q in span] + [clevel[b] for b in cbits])
        for q in span:
            level[q] = d + 1
        for b in cbits:
            clevel[b] = d + 1
        while len(out) <= d:
            out.append([])
        out[d].append(op.id)
    return out
