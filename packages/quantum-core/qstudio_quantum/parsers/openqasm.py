"""OpenQASM 2.0 and OpenQASM 3 (gate-model subset) → QSIR parser.

Supported: version header, includes of the standard libraries, qreg/creg and
qubit/bit declarations, standard gates (qelib1.inc / stdgates.inc names),
register broadcasting, user ``gate`` definitions (expanded inline), measure in
both syntaxes, reset, barrier and single-statement ``if`` conditions on a
register or a single bit.  Everything else (``opaque``, gate modifiers,
loops, subroutines, timing, pulse) is reported as unsupported with its line.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..gates import GATES
from ..qsir import Circuit, Condition, QSIRError, Register, validate
from .common import QASM_ALIASES, ConversionResult, ParseError

_IDENT = r"[A-Za-z_][A-Za-z0-9_]*"


@dataclass
class _GateDef:
    params: list[str]
    qargs: list[str]
    body: list[tuple[str, int]]


def _strip_comments(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


def _statements(src: str) -> list[tuple[str, int]]:
    """Split into (statement, line) respecting { } blocks."""
    out: list[tuple[str, int]] = []
    buf = []
    depth = 0
    line = 1
    start_line = 1
    for ch in src:
        if not buf and ch.strip():
            start_line = line
        if ch == "\n":
            line += 1
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                buf.append(ch)
                out.append(("".join(buf).strip(), start_line))
                buf = []
                continue
        if ch == ";" and depth == 0:
            stmt = "".join(buf).strip()
            if stmt:
                out.append((stmt, start_line))
            buf = []
            continue
        if buf or ch.strip():
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        out.append((tail, start_line))
    return out


def _split_args(s: str) -> list[str]:
    parts, depth, cur = [], 0, []
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur).strip())
    return parts


class _Parser:
    def __init__(self, src: str):
        self.src = src
        self.version = 2
        self.qregs: dict[str, tuple[int, int]] = {}
        self.cregs: dict[str, tuple[int, int]] = {}
        self.nq = 0
        self.nc = 0
        self.gatedefs: dict[str, _GateDef] = {}
        self.ops: list[tuple] = []
        self.res = ConversionResult(framework="openqasm", circuit=None)

    # -------------------------------------------------------------- operands
    def _qubits(self, ref: str, line: int) -> list[int]:
        ref = ref.strip()
        m = re.fullmatch(rf"({_IDENT})\s*\[\s*(\d+)\s*\]", ref)
        if m:
            name, idx = m.group(1), int(m.group(2))
            if name not in self.qregs:
                raise ParseError(f"unknown quantum register '{name}'", line)
            start, size = self.qregs[name]
            if idx >= size:
                raise ParseError(f"index {idx} out of range for '{name}[{size}]'", line)
            return [start + idx]
        if ref in self.qregs:
            start, size = self.qregs[ref]
            return list(range(start, start + size))
        raise ParseError(f"cannot resolve qubit operand '{ref}'", line)

    def _clbits(self, ref: str, line: int) -> list[int]:
        ref = ref.strip()
        m = re.fullmatch(rf"({_IDENT})\s*\[\s*(\d+)\s*\]", ref)
        if m:
            name, idx = m.group(1), int(m.group(2))
            if name not in self.cregs:
                raise ParseError(f"unknown classical register '{name}'", line)
            start, size = self.cregs[name]
            if idx >= size:
                raise ParseError(f"index {idx} out of range for '{name}[{size}]'", line)
            return [start + idx]
        if ref in self.cregs:
            start, size = self.cregs[ref]
            return list(range(start, start + size))
        raise ParseError(f"cannot resolve classical operand '{ref}'", line)

    # ------------------------------------------------------------- statements
    def parse(self) -> ConversionResult:
        stmts = _statements(_strip_comments(self.src))
        for stmt, line in stmts:
            try:
                self._statement(stmt, line, condition=None)
            except ParseError as exc:
                self.res.unsupported_construct(line, stmt, str(exc).split(": ", 1)[-1])
        if self.nq == 0:
            self.res.fidelity = "unsupported"
            self.res.warnings.append({"line": None, "message": "No quantum register declared"})
            return self.res
        c = Circuit(num_qubits=self.nq, num_clbits=self.nc, name="openqasm_circuit")
        for name, (start, size) in self.qregs.items():
            c.registers.append(Register(name, "qubit", start, size))
        for name, (start, size) in self.cregs.items():
            c.registers.append(Register(name, "clbit", start, size))
        for gate, qs, params, cbits, cond, line in self.ops:
            c.add(gate, qs, params=params, clbits=cbits, condition=cond, source_line=line)
        c.metadata = {"source_framework": f"openqasm{self.version}",
                      "opaque": self.res.unsupported}
        try:
            validate(c)
        except QSIRError as exc:
            self.res.fidelity = "unsupported"
            self.res.warnings.append({"line": None, "message": str(exc)})
            return self.res
        self.res.circuit = c
        return self.res

    def _statement(self, stmt: str, line: int, condition: Condition | None) -> None:
        s = stmt.strip()
        low = s.lower()
        if low.startswith("openqasm"):
            ver = s.split()[1] if len(s.split()) > 1 else "2.0"
            self.version = 3 if ver.startswith("3") else 2
            return
        if low.startswith("include"):
            inc = s.split(None, 1)[1].strip().strip('"')
            if inc not in ("qelib1.inc", "stdgates.inc"):
                raise ParseError(f"include '{inc}' is not available")
            return
        m = re.fullmatch(rf"(qreg|creg)\s+({_IDENT})\s*\[\s*(\d+)\s*\]", s)
        if m:
            self._declare(m.group(1) == "qreg", m.group(2), int(m.group(3)))
            return
        m = re.fullmatch(rf"(qubit|bit)\s*(?:\[\s*(\d+)\s*\])?\s+({_IDENT})(?:\s*=\s*(.+))?", s)
        if m:
            if m.group(4):
                raise ParseError("bit initialisers are not supported")
            self._declare(m.group(1) == "qubit", m.group(3), int(m.group(2) or 1))
            return
        if low.startswith("gate "):
            self._gatedef(s, line)
            return
        if low.startswith(("opaque", "def ", "for ", "while ", "box", "delay", "defcal", "cal ", "input", "output",
                           "let ", "const ", "extern", "pragma", "ctrl", "inv", "pow", "negctrl")) or "@" in s:
            raise ParseError("construct is outside the supported OpenQASM subset")
        m = re.fullmatch(r"if\s*\((.+?)\)\s*(.+)", s, flags=re.S)
        if m:
            if condition is not None:
                raise ParseError("nested conditions are not supported")
            cond = self._condition(m.group(1), line)
            body = m.group(2).strip()
            if body.startswith("{") and body.endswith("}"):
                inner = [x for x in _statements(body[1:-1])]
                if len(inner) != 1:
                    raise ParseError("only single-statement if blocks are supported")
                body = inner[0][0]
            self._statement(body, line, cond)
            return
        m = re.fullmatch(r"measure\s+(.+?)\s*->\s*(.+)", s)
        if m:
            self._measure(m.group(1), m.group(2), line, condition)
            return
        m = re.fullmatch(r"(.+?)\s*=\s*measure\s+(.+)", s)
        if m:
            self._measure(m.group(2), m.group(1), line, condition)
            return
        if re.match(r"(reset|barrier)\b", low):
            word, _, rest = s.partition(" ")
            word = word.lower()
            targets: list[int] = []
            for a in _split_args(rest) if rest.strip() else []:
                targets.extend(self._qubits(a, line))
            if word == "barrier":
                self.ops.append(("barrier", targets or list(range(self.nq)), [], [], None, line))
            else:
                for q in targets:
                    self.ops.append(("reset", [q], [], [], condition, line))
            return
        self._gate_call(s, line, condition, {}, {})

    def _declare(self, quantum: bool, name: str, size: int) -> None:
        regs = self.qregs if quantum else self.cregs
        if name in self.qregs or name in self.cregs:
            raise ParseError(f"register '{name}' redeclared")
        if size < 1:
            raise ParseError("register size must be positive")
        if quantum:
            regs[name] = (self.nq, size)
            self.nq += size
        else:
            regs[name] = (self.nc, size)
            self.nc += size

    def _condition(self, text: str, line: int) -> Condition:
        t = text.strip()
        m = re.fullmatch(rf"({_IDENT}(?:\s*\[\s*\d+\s*\])?)\s*==\s*(\d+)", t)
        if m:
            bits = self._clbits(m.group(1), line)
            return Condition(bits, int(m.group(2)))
        m = re.fullmatch(rf"(!?)\s*({_IDENT}\s*\[\s*\d+\s*\])", t)
        if m:
            return Condition(self._clbits(m.group(2), line), 0 if m.group(1) else 1)
        raise ParseError(f"unsupported condition '{t}'")

    def _measure(self, qref: str, cref: str, line: int, cond: Condition | None) -> None:
        qs = self._qubits(qref, line)
        cs = self._clbits(cref, line)
        if len(qs) != len(cs):
            raise ParseError("measure operands have different sizes", line)
        for q, b in zip(qs, cs):
            self.ops.append(("measure", [q], [], [b], cond, line))

    def _gatedef(self, s: str, line: int) -> None:
        m = re.fullmatch(rf"gate\s+({_IDENT})\s*(?:\(([^)]*)\))?\s*([^{{]*)\{{(.*)\}}", s, flags=re.S)
        if not m:
            raise ParseError("malformed gate definition")
        name = m.group(1)
        params = [p.strip() for p in (m.group(2) or "").split(",") if p.strip()]
        qargs = [a.strip() for a in m.group(3).split(",") if a.strip()]
        body = _statements(m.group(4))
        self.gatedefs[name] = _GateDef(params, qargs, [(b, line) for b, _ in body])

    def _gate_call(self, s: str, line: int, cond: Condition | None,
                   qmap: dict[str, int], pmap: dict[str, str], depth: int = 0) -> None:
        if depth > 16:
            raise ParseError("gate definitions nested too deeply")
        m = re.fullmatch(rf"({_IDENT})\s*(?:\((.*?)\))?\s+(.+)", s, flags=re.S)
        if not m:
            raise ParseError(f"cannot parse statement '{s[:60]}'")
        raw, ptxt, atxt = m.group(1), m.group(2), m.group(3)
        params = [self._param(p, pmap) for p in _split_args(ptxt)] if ptxt else []
        args = _split_args(atxt)
        if qmap:
            operand_lists = [[qmap[a]] if a in qmap else self._raise(f"unknown gate argument '{a}'") for a in args]
        else:
            operand_lists = [self._qubits(a, line) for a in args]
        if raw in self.gatedefs:
            gd = self.gatedefs[raw]
            if len(params) != len(gd.params) or len(args) != len(gd.qargs):
                raise ParseError(f"gate '{raw}' called with wrong arity")
            for combo in self._broadcast(operand_lists, line):
                sub_q = dict(zip(gd.qargs, combo))
                sub_p = dict(zip(gd.params, params))
                for stmt, _ in gd.body:
                    if stmt.lower().startswith("barrier"):
                        continue
                    self._gate_call(stmt, line, cond, sub_q, sub_p, depth + 1)
            return
        name = raw.lower()
        if raw == "U":
            name = "u"
        elif raw == "CX":
            name = "cx"
        name = QASM_ALIASES.get(name, name)
        if name == "u2":
            if len(params) != 2:
                raise ParseError("u2 takes two parameters")
            name, params = "u", ["pi/2", params[0], params[1]]
        if name not in GATES or name in ("measure", "reset", "barrier"):
            raise ParseError(f"gate '{raw}' is not in the supported gate set")
        for combo in self._broadcast(operand_lists, line):
            self.ops.append((name, combo, params, [], cond, line))

    @staticmethod
    def _raise(msg: str):
        raise ParseError(msg)

    @staticmethod
    def _broadcast(lists: list[list[int]], line: int) -> list[list[int]]:
        sizes = {len(x) for x in lists if len(x) > 1}
        if len(sizes) > 1:
            raise ParseError("register sizes do not match for broadcast", line)
        n = sizes.pop() if sizes else 1
        return [[x[i] if len(x) > 1 else x[0] for x in lists] for i in range(n)]

    @staticmethod
    def _param(expr: str, pmap: dict[str, str]) -> str | float:
        e = expr.strip()
        for k, v in pmap.items():
            e = re.sub(rf"\b{re.escape(k)}\b", f"({v})", e)
        try:
            return float(e)
        except ValueError:
            return e.replace("π", "pi")


def parse_openqasm(src: str) -> ConversionResult:
    res = _Parser(src).parse()
    if res.circuit is not None and not res.unsupported:
        res.fidelity = "exact"
    return res
