"""Restricted static evaluation of Python AST used by the framework front-ends.

The code-to-circuit converters never execute user code.  They walk the AST,
tracking constant integers/floats, lists, ranges, quantum objects created by
recognised framework constructors and symbolic parameters.  Anything that
cannot be resolved statically raises :class:`Unresolvable`, which the
front-ends turn into a per-line "partial" warning.
"""
from __future__ import annotations

import ast
import math
from dataclasses import dataclass, field
from typing import Any

MAX_UNROLL = 4096


class Unresolvable(Exception):
    pass


@dataclass
class Symbol:
    """A free circuit parameter (e.g. qiskit.circuit.Parameter, a QNode argument)."""

    name: str


@dataclass
class Obj:
    """A recognised framework object (register, circuit, qubit, device, ...)."""

    kind: str
    data: dict[str, Any] = field(default_factory=dict)


_MATH_FUNCS = {"sin", "cos", "tan", "sqrt", "exp", "log", "arcsin", "arccos", "arctan", "asin", "acos", "atan"}


class StaticEnv:
    def __init__(self) -> None:
        self.vars: dict[str, Any] = {}
        self.module_aliases: dict[str, str] = {}  # alias -> canonical module ("numpy", "math", "qiskit", ...)
        self.name_aliases: dict[str, str] = {}    # alias -> canonical dotted name

    # ------------------------------------------------------------ imports
    def record_import(self, node: ast.AST) -> None:
        if isinstance(node, ast.Import):
            for a in node.names:
                self.module_aliases[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module:
            for a in node.names:
                self.name_aliases[a.asname or a.name] = f"{node.module}.{a.name}"

    def dotted(self, node: ast.AST) -> str | None:
        """Canonical dotted name for Name/Attribute chains (resolving import aliases)."""
        parts = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return None
        base = node.id
        if base in self.name_aliases:
            base = self.name_aliases[base]
        elif base in self.module_aliases:
            base = self.module_aliases[base]
        return ".".join([base] + list(reversed(parts)))

    # --------------------------------------------------------- evaluation
    def eval(self, node: ast.AST) -> Any:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float, str, bool)) or node.value is None:
                return node.value
            raise Unresolvable("unsupported constant")
        if isinstance(node, ast.Name):
            if node.id in self.vars:
                return self.vars[node.id]
            d = self.dotted(node)
            if d in ("math.pi", "numpy.pi", "cmath.pi"):
                return math.pi
            if node.id == "pi":
                return math.pi
            raise Unresolvable(f"name '{node.id}' is not statically known")
        if isinstance(node, ast.Attribute):
            d = self.dotted(node)
            if d and d.split(".")[-1] == "pi" and d.split(".")[0] in ("numpy", "math", "cmath", "pennylane", "cirq"):
                return math.pi
            base = self.eval(node.value) if isinstance(node.value, ast.Name) and node.value.id in self.vars else None
            if isinstance(base, Obj) and node.attr in base.data:
                return base.data[node.attr]
            raise Unresolvable(f"attribute '{ast.unparse(node)}' is not statically known")
        if isinstance(node, (ast.List, ast.Tuple)):
            out = []
            for e in node.elts:
                if isinstance(e, ast.Starred):
                    out.extend(list(self.eval(e.value)))
                else:
                    out.append(self.eval(e))
            return out
        if isinstance(node, ast.UnaryOp):
            v = self.eval(node.operand)
            if isinstance(node.op, ast.USub):
                return _neg(v)
            if isinstance(node.op, ast.UAdd):
                return v
            raise Unresolvable("unsupported unary operator")
        if isinstance(node, ast.BinOp):
            a, b = self.eval(node.left), self.eval(node.right)
            return _binop(node.op, a, b)
        if isinstance(node, ast.Subscript):
            base = self.eval(node.value)
            idx = node.slice
            if isinstance(idx, ast.Slice):
                lo = self.eval(idx.lower) if idx.lower else None
                hi = self.eval(idx.upper) if idx.upper else None
                st = self.eval(idx.step) if idx.step else None
                if isinstance(base, Obj) and "items" in base.data:
                    return base.data["items"][lo:hi:st]
                if isinstance(base, list):
                    return base[lo:hi:st]
                raise Unresolvable("unsupported slice")
            i = self.eval(idx)
            if isinstance(base, Obj) and "items" in base.data:
                return base.data["items"][i]
            if isinstance(base, (list, tuple, range)) and isinstance(i, int):
                return base[i]
            if isinstance(base, dict):
                return base[i]
            raise Unresolvable("unsupported subscript")
        if isinstance(node, ast.Call):
            d = self.dotted(node.func)
            if d in ("range", "builtins.range"):
                args = [self.eval(a) for a in node.args]
                if not all(isinstance(a, int) for a in args):
                    raise Unresolvable("range() bounds must be static integers")
                r = list(range(*args))
                if len(r) > MAX_UNROLL:
                    raise Unresolvable("range too large to unroll statically")
                return r
            if d == "len":
                v = self.eval(node.args[0])
                if isinstance(v, Obj) and "items" in v.data:
                    return len(v.data["items"])
                return len(v)
            if d in ("list", "tuple") and node.args:
                v = self.eval(node.args[0])
                return list(v.data["items"]) if isinstance(v, Obj) and "items" in v.data else list(v)
            if d in ("float", "int") and node.args:
                v = self.eval(node.args[0])
                if isinstance(v, (int, float)):
                    return float(v) if d == "float" else int(v)
            if d and d.split(".")[-1] in _MATH_FUNCS and d.split(".")[0] in ("numpy", "math"):
                v = self.eval(node.args[0])
                fn = d.split(".")[-1]
                if isinstance(v, (int, float)):
                    return getattr(math, {"arcsin": "asin", "arccos": "acos", "arctan": "atan"}.get(fn, fn))(v)
                return f"{fn}({_expr(v)})"
            raise Unresolvable(f"call '{ast.unparse(node.func)}' is not statically evaluable")
        if isinstance(node, ast.ListComp) and len(node.generators) == 1:
            gen = node.generators[0]
            if gen.ifs or not isinstance(gen.target, ast.Name):
                raise Unresolvable("unsupported comprehension")
            seq = self.eval(gen.iter)
            seq = seq.data["items"] if isinstance(seq, Obj) and "items" in seq.data else seq
            out = []
            saved = self.vars.get(gen.target.id, _MISSING)
            for v in seq:
                self.vars[gen.target.id] = v
                out.append(self.eval(node.elt))
            if saved is _MISSING:
                self.vars.pop(gen.target.id, None)
            else:
                self.vars[gen.target.id] = saved
            return out
        raise Unresolvable(f"expression '{ast.unparse(node)[:60]}' is not statically evaluable")


_MISSING = object()


def _expr(v: Any) -> str:
    if isinstance(v, Symbol):
        return v.name
    if isinstance(v, (int, float)):
        return repr(float(v))
    if isinstance(v, str):
        return f"({v})"
    raise Unresolvable("non-numeric value in parameter expression")


def _neg(v: Any) -> Any:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return -v
    return f"-{_expr(v)}"


_OPS = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.Pow: "**", ast.FloorDiv: "//", ast.Mod: "%"}


def _binop(op: ast.operator, a: Any, b: Any) -> Any:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        if isinstance(op, ast.Add):
            return a + b
        if isinstance(op, ast.Sub):
            return a - b
        if isinstance(op, ast.Mult):
            return a * b
        if isinstance(op, ast.Div):
            return a / b
        if isinstance(op, ast.FloorDiv):
            return a // b
        if isinstance(op, ast.Mod):
            return a % b
        if isinstance(op, ast.Pow):
            return a**b
    if isinstance(a, list) and isinstance(b, list) and isinstance(op, ast.Add):
        return a + b
    sym = _OPS.get(type(op))
    if sym is None or sym in ("//", "%"):
        raise Unresolvable("unsupported operator on symbolic value")
    return f"{_expr(a)}{sym}{_expr(b)}"


def param_value(v: Any) -> float | str:
    """Convert a statically evaluated value into a QSIR parameter."""
    if isinstance(v, bool):
        raise Unresolvable("boolean is not a valid gate parameter")
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, Symbol):
        return v.name
    if isinstance(v, str):
        return v
    raise Unresolvable("gate parameter is not numeric or symbolic")


def kwarg(call: ast.Call, name: str) -> ast.AST | None:
    for k in call.keywords:
        if k.arg == name:
            return k.value
    return None
