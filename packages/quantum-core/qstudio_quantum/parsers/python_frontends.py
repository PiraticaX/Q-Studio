"""Static Qiskit / Cirq / PennyLane source → QSIR front-ends.

Only statically identifiable constructs are converted (spec §13.4).  User code
is parsed with :mod:`ast`; it is never executed by these converters.
"""
from __future__ import annotations

import ast
from typing import Any, Callable

from ..qsir import Circuit, Condition, QSIRError, Register, validate
from .common import ConversionResult
from .pystatic import MAX_UNROLL, Obj, StaticEnv, Symbol, Unresolvable, kwarg, param_value

EXECUTION_HINT = ("Statements that execute, transpile or print the circuit were not interpreted; "
                  "Q-Studio runs the extracted circuit on the backend selected in the run configuration.")


class _Base:
    framework = "python"

    def __init__(self, src: str):
        self.src = src
        self.env = StaticEnv()
        self.res = ConversionResult(framework=self.framework, circuit=None)
        self.functions: dict[str, ast.FunctionDef] = {}
        self.cond_stack: list[Condition] = []
        self.ignored_lines: list[int] = []

    # ------------------------------------------------------------ walking
    def parse(self) -> ConversionResult:
        try:
            tree = ast.parse(self.src)
        except SyntaxError as exc:
            self.res.fidelity = "unsupported"
            self.res.warnings.append({"line": exc.lineno, "message": f"Python syntax error: {exc.msg}"})
            return self.res
        self.walk(tree.body)
        self.after_walk()
        return self.finish()

    def walk(self, stmts: list[ast.stmt]) -> None:
        for s in stmts:
            try:
                self.stmt(s)
            except Unresolvable as exc:
                if self.touches_quantum(s):
                    self.res.unsupported_construct(getattr(s, "lineno", None), ast.unparse(s).split("\n")[0], str(exc))
                else:
                    self._forget_targets(s)

    def _forget_targets(self, s: ast.stmt) -> None:
        targets = s.targets if isinstance(s, ast.Assign) else [getattr(s, "target", None)]
        for t in targets:
            for n in ast.walk(t) if t is not None else []:
                if isinstance(n, ast.Name):
                    self.env.vars.pop(n.id, None)

    def touches_quantum(self, node: ast.AST) -> bool:
        for n in ast.walk(node):
            if isinstance(n, ast.Name):
                v = self.env.vars.get(n.id)
                if isinstance(v, Obj) or (isinstance(v, list) and any(isinstance(x, Obj) for x in v)):
                    return True
        return False

    def stmt(self, s: ast.stmt) -> None:
        if isinstance(s, (ast.Import, ast.ImportFrom)):
            self.env.record_import(s)
        elif isinstance(s, ast.Assign):
            if not self.handle_assign(s):
                val = self.env.eval(s.value)
                for t in s.targets:
                    self.bind(t, val)
        elif isinstance(s, ast.AnnAssign) and s.value is not None:
            fake = ast.Assign(targets=[s.target], value=s.value, lineno=s.lineno)
            self.stmt(fake)
        elif isinstance(s, ast.AugAssign):
            if not self.handle_augassign(s):
                cur = self.env.eval(s.target)
                from .pystatic import _binop
                self.bind(s.target, _binop(s.op, cur, self.env.eval(s.value)))
        elif isinstance(s, ast.Expr):
            if isinstance(s.value, ast.Call):
                if isinstance(s.value.func, ast.Name) and s.value.func.id in ("print", "display", "repr", "str"):
                    self.ignored_lines.append(s.lineno)
                    return
                if not self.handle_call_stmt(s.value, s.lineno):
                    if self.touches_quantum(s):
                        raise Unresolvable(f"'{ast.unparse(s.value.func)}' is not a supported operation")
                    self.ignored_lines.append(s.lineno)
        elif isinstance(s, ast.For):
            if not isinstance(s.target, (ast.Name, ast.Tuple)):
                raise Unresolvable("unsupported loop target")
            seq = self.env.eval(s.iter)
            if isinstance(seq, Obj) and "items" in seq.data:
                seq = seq.data["items"]
            if not isinstance(seq, list) or len(seq) > MAX_UNROLL:
                raise Unresolvable("loop is not statically unrollable")
            if s.orelse:
                raise Unresolvable("for/else is not supported")
            for v in seq:
                self.bind(s.target, v)
                self.walk(s.body)
        elif isinstance(s, ast.If):
            if self._is_main_guard(s.test):
                self.walk(s.body)
                return
            try:
                cond = self.env.eval(s.test)
            except Unresolvable:
                if self.touches_quantum(s):
                    raise Unresolvable("branch condition depends on runtime values")
                return
            self.walk(s.body if cond else s.orelse)
        elif isinstance(s, ast.With):
            if not self.handle_with(s):
                self.walk(s.body)
        elif isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.functions[s.name] = s  # type: ignore[assignment]
            self.handle_function(s)  # type: ignore[arg-type]
        elif isinstance(s, ast.Return):
            self.handle_return(s)
        elif isinstance(s, (ast.Pass, ast.Assert)):
            return
        else:
            if self.touches_quantum(s):
                raise Unresolvable(f"{type(s).__name__} statements are not statically supported")

    @staticmethod
    def _is_main_guard(test: ast.AST) -> bool:
        return (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
                and test.left.id == "__name__")

    def bind(self, target: ast.AST, val: Any) -> None:
        if isinstance(target, ast.Name):
            self.env.vars[target.id] = val
        elif isinstance(target, (ast.Tuple, ast.List)):
            items = val.data["items"] if isinstance(val, Obj) and "items" in val.data else val
            if not isinstance(items, (list, tuple)) or len(items) != len(target.elts):
                raise Unresolvable("cannot unpack value statically")
            for t, v in zip(target.elts, items):
                self.bind(t, v)
        else:
            raise Unresolvable("unsupported assignment target")

    # hooks -------------------------------------------------------------
    def handle_assign(self, s: ast.Assign) -> bool:
        return False

    def handle_augassign(self, s: ast.AugAssign) -> bool:
        return False

    def handle_call_stmt(self, call: ast.Call, line: int) -> bool:
        return False

    def handle_with(self, s: ast.With) -> bool:
        return False

    def handle_function(self, f: ast.FunctionDef) -> None:
        pass

    def handle_return(self, s: ast.Return) -> None:
        pass

    def after_walk(self) -> None:
        pass

    def build_circuit(self) -> Circuit | None:
        raise NotImplementedError

    def finish(self) -> ConversionResult:
        circ = self.build_circuit()
        if circ is None:
            self.res.fidelity = "unsupported"
            if not self.res.warnings:
                self.res.warnings.append({"line": None, "message": f"No statically identifiable {self.framework} circuit was found"})
            return self.res
        circ.metadata.setdefault("source_framework", self.framework)
        circ.metadata["opaque"] = self.res.unsupported
        try:
            validate(circ)
        except QSIRError as exc:
            self.res.fidelity = "unsupported"
            self.res.warnings.append({"line": None, "message": f"Extracted circuit is invalid: {exc}"})
            return self.res
        self.res.circuit = circ
        if self.ignored_lines:
            self.res.assumptions.append(EXECUTION_HINT)
        return self.res


# ======================================================================= Qiskit
_QISKIT_GATES: dict[str, tuple[str, int, int]] = {
    # method: (qsir gate, n_params, n_qubits)
    "h": ("h", 0, 1), "x": ("x", 0, 1), "y": ("y", 0, 1), "z": ("z", 0, 1), "s": ("s", 0, 1),
    "sdg": ("sdg", 0, 1), "t": ("t", 0, 1), "tdg": ("tdg", 0, 1), "sx": ("sx", 0, 1), "sxdg": ("sxdg", 0, 1),
    "id": ("id", 0, 1), "i": ("id", 0, 1), "p": ("p", 1, 1), "rx": ("rx", 1, 1), "ry": ("ry", 1, 1),
    "rz": ("rz", 1, 1), "u": ("u", 3, 1), "u3": ("u", 3, 1), "u1": ("p", 1, 1),
    "cx": ("cx", 0, 2), "cnot": ("cx", 0, 2), "cy": ("cy", 0, 2), "cz": ("cz", 0, 2), "ch": ("ch", 0, 2),
    "swap": ("swap", 0, 2), "iswap": ("iswap", 0, 2), "ecr": ("ecr", 0, 2), "crx": ("crx", 1, 2),
    "cry": ("cry", 1, 2), "crz": ("crz", 1, 2), "cp": ("cp", 1, 2), "cu1": ("cp", 1, 2),
    "rxx": ("rxx", 1, 2), "ryy": ("ryy", 1, 2), "rzz": ("rzz", 1, 2),
    "ccx": ("ccx", 0, 3), "toffoli": ("ccx", 0, 3), "cswap": ("cswap", 0, 3), "fredkin": ("cswap", 0, 3),
}


class QiskitFrontEnd(_Base):
    framework = "qiskit"

    def __init__(self, src: str):
        super().__init__(src)
        self.circuits: dict[str, dict[str, Any]] = {}
        self.order: list[str] = []
        self.next_reg = 0

    def _ctor(self, call: ast.Call) -> str | None:
        d = self.env.dotted(call.func) or ""
        return d.split(".")[-1] if (d.startswith("qiskit") or d in ("QuantumCircuit", "QuantumRegister",
                                     "ClassicalRegister", "Parameter")) else None

    def handle_assign(self, s: ast.Assign) -> bool:
        v = s.value
        if not isinstance(v, ast.Call) or len(s.targets) != 1 or not isinstance(s.targets[0], ast.Name):
            # chained c_if on assignment etc. falls through to generic eval
            return False
        name = s.targets[0].id
        ctor = self._ctor(v)
        if ctor in ("QuantumRegister", "ClassicalRegister"):
            size = self.env.eval(v.args[0]) if v.args else self.env.eval(kwarg(v, "size"))
            label_node = v.args[1] if len(v.args) > 1 else kwarg(v, "name")
            label = self.env.eval(label_node) if label_node is not None else name
            if not isinstance(size, int) or size < 1:
                raise Unresolvable("register size must be a positive static integer")
            kind = "qreg" if ctor == "QuantumRegister" else "creg"
            reg = Obj(kind, {"name": label, "size": size, "items": [], "circuit": None})
            reg.data["items"] = [Obj("qbit" if kind == "qreg" else "cbit", {"reg": reg, "index": i}) for i in range(size)]
            self.env.vars[name] = reg
            return True
        if ctor == "Parameter":
            label = self.env.eval(v.args[0]) if v.args else name
            sym = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in str(label)) or name
            if not sym[0].isalpha():
                sym = "p_" + sym
            greek = {"θ": "theta", "φ": "phi", "λ": "lam", "γ": "gamma", "β": "beta", "α": "alpha"}
            sym = greek.get(str(label), sym)
            self.env.vars[name] = Symbol(sym)
            return True
        if ctor == "QuantumCircuit":
            self._new_circuit(name, v)
            return True
        # qc2 = qc.copy() etc are unsupported; gate call with assignment (inst = qc.h(0))
        if isinstance(v.func, ast.Attribute) and self._circuit_of(v.func.value):
            self.handle_call_stmt(v, s.lineno)
            return True
        return False

    def _new_circuit(self, var: str, call: ast.Call) -> None:
        circ = {"qubits": 0, "clbits": 0, "qregs": [], "cregs": [], "ops": [], "name": var}
        nm = kwarg(call, "name")
        if nm is not None:
            circ["name"] = str(self.env.eval(nm))
        ints = []
        for a in call.args:
            val = self.env.eval(a)
            if isinstance(val, Obj) and val.kind in ("qreg", "creg"):
                self._attach_reg(circ, val)
            elif isinstance(val, int):
                ints.append(val)
            else:
                raise Unresolvable("QuantumCircuit arguments must be integers or registers")
        if ints:
            if len(ints) > 2:
                raise Unresolvable("unsupported QuantumCircuit signature")
            q = Obj("qreg", {"name": "q", "size": ints[0], "items": []})
            q.data["items"] = [Obj("qbit", {"reg": q, "index": i}) for i in range(ints[0])]
            self._attach_reg(circ, q)
            if len(ints) == 2 and ints[1] > 0:
                c = Obj("creg", {"name": "c", "size": ints[1], "items": []})
                c.data["items"] = [Obj("cbit", {"reg": c, "index": i}) for i in range(ints[1])]
                self._attach_reg(circ, c)
        self.circuits[var] = circ
        self.order.append(var)
        self.env.vars[var] = Obj("circuit", {"key": var})
        self._sync(var)

    def _sync(self, var: str) -> None:
        circ = self.circuits[var]
        obj = self.env.vars.get(var)
        if isinstance(obj, Obj):
            obj.data["qubits"] = list(range(circ["qubits"]))
            obj.data["clbits"] = list(range(circ["clbits"]))
            obj.data["num_qubits"] = circ["qubits"]
            obj.data["num_clbits"] = circ["clbits"]

    def _attach_reg(self, circ: dict, reg: Obj) -> None:
        if reg.kind == "qreg":
            reg.data["offset"] = circ["qubits"]
            circ["qubits"] += reg.data["size"]
            circ["qregs"].append(reg)
        else:
            reg.data["offset"] = circ["clbits"]
            circ["clbits"] += reg.data["size"]
            circ["cregs"].append(reg)

    def _circuit_of(self, node: ast.AST) -> dict | None:
        if isinstance(node, ast.Name):
            v = self.env.vars.get(node.id)
            if isinstance(v, Obj) and v.kind == "circuit":
                return self.circuits[v.data["key"]]
        return None

    def _key_of(self, node: ast.AST) -> str:
        return self.env.vars[node.id].data["key"]  # type: ignore[attr-defined]

    def _qubit_list(self, circ: dict, val: Any) -> list[int]:
        if isinstance(val, bool):
            raise Unresolvable("invalid qubit")
        if isinstance(val, int):
            if not 0 <= val < circ["qubits"]:
                raise Unresolvable(f"qubit index {val} out of range")
            return [val]
        if isinstance(val, Obj):
            if val.kind == "qbit":
                return [val.data["reg"].data["offset"] + val.data["index"]]
            if val.kind == "qreg":
                return [val.data["offset"] + i for i in range(val.data["size"])]
        if isinstance(val, list):
            out: list[int] = []
            for v in val:
                out.extend(self._qubit_list(circ, v))
            return out
        raise Unresolvable("qubit argument is not statically resolvable")

    def _clbit_list(self, circ: dict, val: Any) -> list[int]:
        if isinstance(val, int) and not isinstance(val, bool):
            if not 0 <= val < circ["clbits"]:
                raise Unresolvable(f"classical bit {val} out of range")
            return [val]
        if isinstance(val, Obj):
            if val.kind == "cbit":
                return [val.data["reg"].data["offset"] + val.data["index"]]
            if val.kind == "creg":
                return [val.data["offset"] + i for i in range(val.data["size"])]
        if isinstance(val, list):
            out: list[int] = []
            for v in val:
                out.extend(self._clbit_list(circ, v))
            return out
        raise Unresolvable("classical bit argument is not statically resolvable")

    def _cond_from(self, circ: dict, target: Any, value: Any) -> Condition:
        bits = self._clbit_list(circ, target)
        if isinstance(value, bool):
            value = int(value)
        if not isinstance(value, int):
            raise Unresolvable("condition value must be a static integer")
        return Condition(bits, value)

    def handle_call_stmt(self, call: ast.Call, line: int) -> bool:
        cond = None
        # qc.x(0).c_if(cr, 1)
        if isinstance(call.func, ast.Attribute) and call.func.attr == "c_if" and isinstance(call.func.value, ast.Call):
            inner = call.func.value
            circ = self._circuit_of(inner.func.value) if isinstance(inner.func, ast.Attribute) else None
            if circ is None:
                return False
            cond = self._cond_from(circ, self.env.eval(call.args[0]), self.env.eval(call.args[1]))
            call = inner
        if not isinstance(call.func, ast.Attribute):
            return False
        circ = self._circuit_of(call.func.value)
        if circ is None:
            return False
        method = call.func.attr
        cond = cond or (self.cond_stack[-1] if self.cond_stack else None)
        args = [self.env.eval(a) for a in call.args]
        if method in _QISKIT_GATES:
            gate, npar, nq = _QISKIT_GATES[method]
            names = {"theta": 0, "phi": 1, "lam": 2}
            params = [param_value(a) for a in args[:npar]]
            qargs = args[npar:]
            for k in call.keywords:
                if k.arg in names and npar:
                    params.append(param_value(self.env.eval(k.value)))
                elif k.arg in ("qubit", "control_qubit", "target_qubit", "qubit1", "qubit2", "control_qubit1",
                               "control_qubit2", "target_qubit1", "target_qubit2"):
                    qargs.append(self.env.eval(k.value))
                elif k.arg in ("label", "ctrl_state"):
                    if k.arg == "ctrl_state":
                        raise Unresolvable("ctrl_state is not supported")
            if method == "u1":
                pass
            if len(params) != npar or len(qargs) != nq:
                raise Unresolvable(f"unexpected arguments for '{method}'")
            lists = [self._qubit_list(circ, a) for a in qargs]
            sizes = {len(x) for x in lists if len(x) > 1}
            if len(sizes) > 1:
                raise Unresolvable("broadcast operands differ in size")
            reps = sizes.pop() if sizes else 1
            for i in range(reps):
                qs = [x[i] if len(x) > 1 else x[0] for x in lists]
                circ["ops"].append((gate, qs, params, [], cond, line))
            return True
        if method == "measure":
            qs = self._qubit_list(circ, args[0] if args else self.env.eval(kwarg(call, "qubit")))
            cs = self._clbit_list(circ, args[1] if len(args) > 1 else self.env.eval(kwarg(call, "cbit")))
            if len(qs) != len(cs):
                raise Unresolvable("measure() operand sizes differ")
            for q, c in zip(qs, cs):
                circ["ops"].append(("measure", [q], [], [c], cond, line))
            return True
        if method in ("measure_all", "measure_active"):
            if method == "measure_active":
                raise Unresolvable("measure_active depends on runtime analysis")
            add_bits = True
            ab = kwarg(call, "add_bits")
            if ab is not None:
                add_bits = bool(self.env.eval(ab))
            if add_bits:
                reg = Obj("creg", {"name": "meas", "size": circ["qubits"], "items": []})
                self._attach_reg(circ, reg)
                base = reg.data["offset"]
                self._sync(self._key_of(call.func.value))
            else:
                base = 0
            circ["ops"].append(("barrier", list(range(circ["qubits"])), [], [], None, line))
            for q in range(circ["qubits"]):
                circ["ops"].append(("measure", [q], [], [base + q], cond, line))
            return True
        if method == "barrier":
            qs = self._qubit_list(circ, args) if args else list(range(circ["qubits"]))
            circ["ops"].append(("barrier", qs, [], [], None, line))
            return True
        if method == "reset":
            for q in self._qubit_list(circ, args[0]):
                circ["ops"].append(("reset", [q], [], [], cond, line))
            return True
        if method == "mcx":
            controls = self._qubit_list(circ, args[0])
            target = self._qubit_list(circ, args[1])
            if len(controls) == 1:
                circ["ops"].append(("cx", controls + target, [], [], cond, line))
                return True
            if len(controls) == 2:
                circ["ops"].append(("ccx", controls + target, [], [], cond, line))
                return True
            raise Unresolvable("mcx with more than two controls is kept as source only")
        if method in ("draw", "depth", "size", "count_ops", "num_qubits", "width", "decompose", "copy"):
            return True  # read-only helpers
        if method in ("add_register",):
            for a in args:
                if isinstance(a, Obj) and a.kind in ("qreg", "creg"):
                    self._attach_reg(circ, a)
                else:
                    raise Unresolvable("add_register needs register objects")
            self._sync(self._key_of(call.func.value))
            return True
        raise Unresolvable(f"QuantumCircuit.{method}() is not representable in QSIR")

    def handle_with(self, s: ast.With) -> bool:
        item = s.items[0].context_expr if len(s.items) == 1 else None
        if (isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute)
                and item.func.attr == "if_test"):
            circ = self._circuit_of(item.func.value)
            if circ is None:
                return False
            target = self.env.eval(item.args[0])
            if not (isinstance(target, list) and len(target) == 2):
                raise Unresolvable("if_test expects a (classical target, value) tuple")
            if self.cond_stack:
                raise Unresolvable("nested if_test blocks are not supported")
            self.cond_stack.append(self._cond_from(circ, target[0], target[1]))
            try:
                self.walk(s.body)
            finally:
                self.cond_stack.pop()
            return True
        return False

    def after_walk(self) -> None:
        if not self.order and self.functions:
            # Common pattern: circuit built inside a function. Walk function bodies once.
            for f in self.functions.values():
                for a in f.args.args:
                    self.env.vars.pop(a.arg, None)
                self.walk(f.body)

    def build_circuit(self) -> Circuit | None:
        if not self.order:
            return None
        best = max(self.order, key=lambda k: len(self.circuits[k]["ops"]))
        if len(self.order) > 1:
            self.res.warnings.append({"line": None, "message": f"{len(self.order)} QuantumCircuit objects found; "
                                      f"using '{best}' (most operations)."})
        cd = self.circuits[best]
        c = Circuit(num_qubits=cd["qubits"], num_clbits=cd["clbits"], name=cd["name"])
        for r in cd["qregs"]:
            c.registers.append(Register(r.data["name"], "qubit", r.data["offset"], r.data["size"]))
        for r in cd["cregs"]:
            c.registers.append(Register(r.data["name"], "clbit", r.data["offset"], r.data["size"]))
        for gate, qs, params, cs, cond, line in cd["ops"]:
            c.add(gate, qs, params=params, clbits=cs, condition=cond, source_line=line)
        syms = {p for o in c.operations for p in o.params if isinstance(p, str)}
        from ..qsir import free_symbols
        names = set().union(*[free_symbols(p) for p in syms]) if syms else set()
        if names:
            c.metadata["symbolic_parameters"] = sorted(names)
        return c


# ========================================================================= Cirq
_CIRQ_FIXED = {"H": "h", "X": "x", "Y": "y", "Z": "z", "S": "s", "T": "t", "I": "id",
               "CNOT": "cx", "CX": "cx", "CZ": "cz", "SWAP": "swap", "ISWAP": "iswap",
               "CCX": "ccx", "TOFFOLI": "ccx", "CCNOT": "ccx", "CSWAP": "cswap", "FREDKIN": "cswap"}
_CIRQ_ROT = {"rx": "rx", "ry": "ry", "rz": "rz"}


class CirqFrontEnd(_Base):
    framework = "cirq"

    def __init__(self, src: str):
        super().__init__(src)
        self.circuits: dict[str, list] = {}
        self.order: list[str] = []
        self.qubit_keys: dict[tuple, int] = {}
        self.meas_keys: dict[str, list[int]] = {}
        self.exponent_used = False

    def _qubit(self, key: tuple) -> Obj:
        return Obj("cqubit", {"key": key})

    def _is_cirq(self, d: str | None) -> bool:
        return bool(d) and d.startswith("cirq")

    def eval_value(self, node: ast.AST) -> Any:
        """Extended evaluator that understands cirq qubit and gate expressions."""
        if isinstance(node, ast.Call):
            d = self.env.dotted(node.func)
            if d in ("cirq.LineQubit.range",):
                args = [self.env.eval(a) for a in node.args]
                return [self._qubit(("line", i)) for i in range(*args)]
            if d == "cirq.LineQubit":
                return self._qubit(("line", int(self.env.eval(node.args[0]))))
            if d == "cirq.GridQubit":
                return self._qubit(("grid", int(self.env.eval(node.args[0])), int(self.env.eval(node.args[1]))))
            if d == "cirq.GridQubit.rect":
                r, c = (int(self.env.eval(a)) for a in node.args[:2])
                return [self._qubit(("grid", i, j)) for i in range(r) for j in range(c)]
            if d == "cirq.NamedQubit":
                return self._qubit(("named", str(self.env.eval(node.args[0]))))
            if d == "cirq.NamedQubit.range":
                n = int(self.env.eval(node.args[0]))
                prefix = str(self.env.eval(kwarg(node, "prefix"))) if kwarg(node, "prefix") is not None else "q"
                return [self._qubit(("named", f"{prefix}{i}")) for i in range(n)]
            ops = self.ops_from(node)
            if ops is not None:
                return Obj("ops", {"items": ops})
        if (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow) and isinstance(node.left, ast.Call)
                and self._gate_from(node.left.func) is not None):
            # Operation raised to a power, e.g. cirq.Z(q) ** 0.25 ≡ (cirq.Z ** 0.25)(q)
            synthetic = ast.Call(func=ast.BinOp(left=node.left.func, op=ast.Pow(), right=node.right),
                                 args=node.left.args, keywords=[], lineno=node.lineno)
            ops = self.ops_from(synthetic)
            if ops is not None:
                return Obj("ops", {"items": ops})
        if isinstance(node, ast.ListComp) and len(node.generators) == 1 and not node.generators[0].ifs:
            gen = node.generators[0]
            seq = self.eval_value(gen.iter)
            seq = seq.data["items"] if isinstance(seq, Obj) and "items" in seq.data else seq
            out = []
            for v in seq:
                self.bind(gen.target, v)
                out.append(self.eval_value(node.elt))
            return out
        if isinstance(node, (ast.List, ast.Tuple)):
            return [self.eval_value(e) if not isinstance(e, ast.Starred) else self.eval_value(e.value) for e in node.elts]
        return self.env.eval(node)

    def _gate_from(self, node: ast.AST) -> tuple[str, list] | None:
        """Resolve a gate object expression (cirq.H, cirq.rx(t), cirq.X**0.5)."""
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "controlled"
                and not node.args and not node.keywords):
            inner = self._gate_from(node.func.value)
            ctrl = {"y": "cy", "h": "ch", "x": "cx", "z": "cz", "rx": "crx", "ry": "cry", "rz": "crz", "p": "cp",
                    "swap": "cswap", "cx": "ccx"}
            if inner and inner[0] in ctrl:
                return ctrl[inner[0]], inner[1]
            return None
        if isinstance(node, ast.Call):
            d = self.env.dotted(node.func) or ""
            pow_gates = {"ZPowGate": "p", "CZPowGate": "cp", "XXPowGate": "rxx", "YYPowGate": "ryy", "ZZPowGate": "rzz",
                         "XPowGate": "rx", "YPowGate": "ry"}
            short = d.split(".")[-1]
            if self._is_cirq(d) and short in pow_gates:
                from .pystatic import _binop
                e = kwarg(node, "exponent")
                exp = self.env.eval(e) if e is not None else 1.0
                shift = kwarg(node, "global_shift")
                shift_v = self.env.eval(shift) if shift is not None else 0.0
                angle = _binop(ast.Mult(), exp, 3.141592653589793)
                gate = pow_gates[short]
                if gate in ("rxx", "ryy", "rzz", "rx", "ry") and shift_v != -0.5:
                    self.exponent_used = True
                if gate in ("p", "cp") and shift_v != 0.0:
                    self.exponent_used = True
                return gate, [param_value(angle)]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            base = self.env.dotted(node.left) or ""
            exp = self.env.eval(node.right)
            name = base.split(".")[-1]
            if not self._is_cirq(base):
                return None
            from .pystatic import _binop
            angle = _binop(ast.Mult(), exp, 3.141592653589793)
            if isinstance(exp, (int, float)) and name in ("Z",) and abs(exp - 0.5) < 1e-12:
                return "s", []
            if isinstance(exp, (int, float)) and name in ("Z",) and abs(exp - 0.25) < 1e-12:
                return "t", []
            if isinstance(exp, (int, float)) and name == "X" and abs(exp - 0.5) < 1e-12:
                return "sx", []
            if isinstance(exp, (int, float)) and name == "X" and abs(exp + 0.5) < 1e-12:
                return "sxdg", []
            if isinstance(exp, (int, float)) and name == "S" and abs(exp + 1) < 1e-12:
                return "sdg", []
            if isinstance(exp, (int, float)) and name == "T" and abs(exp + 1) < 1e-12:
                return "tdg", []
            if name == "Z":
                return "p", [param_value(angle)]
            if name == "CZ":
                return "cp", [param_value(angle)]
            if name in ("X", "Y"):
                self.exponent_used = True
                return ("rx" if name == "X" else "ry"), [param_value(angle)]
            return None
        if isinstance(node, ast.Call):
            d = self.env.dotted(node.func) or ""
            if self._is_cirq(d) and d.split(".")[-1] in _CIRQ_ROT:
                a = node.args[0] if node.args else kwarg(node, "rads")
                return _CIRQ_ROT[d.split(".")[-1]], [param_value(self.env.eval(a))]
            return None
        d = self.env.dotted(node) or ""
        if self._is_cirq(d) and d.split(".")[-1] in _CIRQ_FIXED:
            return _CIRQ_FIXED[d.split(".")[-1]], []
        return None

    def _flatten_qubits(self, vals: list) -> list[Obj]:
        out = []
        for v in vals:
            if isinstance(v, list):
                out.extend(self._flatten_qubits(v))
            elif isinstance(v, Obj) and v.kind == "cqubit":
                out.append(v)
            else:
                raise Unresolvable("operand is not a cirq qubit")
        return out

    def ops_from(self, call: ast.Call) -> list | None:
        d = self.env.dotted(call.func) or ""
        line = call.lineno
        if d == "cirq.measure":
            qs = []
            for a in call.args:
                v = self.eval_value(a.value if isinstance(a, ast.Starred) else a)
                qs.extend(self._flatten_qubits(v if isinstance(v, list) else [v]))
            key = kwarg(call, "key")
            k = str(self.env.eval(key)) if key is not None else ",".join(str(q.data["key"][-1]) for q in qs)
            return [("measure", qs, [], k, line)]
        if d == "cirq.reset":
            q = self._flatten_qubits([self.eval_value(call.args[0])])
            return [("reset", q, [], None, line)]
        # gate.on(q) / gate.on_each(qs)
        if isinstance(call.func, ast.Attribute) and call.func.attr in ("on", "on_each"):
            g = self._gate_from(call.func.value)
            if g is None:
                return None
            vals = [self.eval_value(a.value if isinstance(a, ast.Starred) else a) for a in call.args]
            qs = self._flatten_qubits(vals)
            if call.func.attr == "on_each":
                return [(g[0], [q], g[1], None, line) for q in qs]
            return [(g[0], qs, g[1], None, line)]
        # gate(q0, q1)
        g = self._gate_from(call.func)
        if g is not None:
            vals = [self.eval_value(a.value if isinstance(a, ast.Starred) else a) for a in call.args]
            return [(g[0], self._flatten_qubits(vals), g[1], None, line)]
        return None

    def _collect(self, v: Any) -> list:
        if isinstance(v, Obj) and v.kind == "ops":
            return list(v.data["items"])
        if isinstance(v, list):
            out = []
            for x in v:
                out.extend(self._collect(x))
            return out
        raise Unresolvable("value is not a cirq operation")

    def handle_assign(self, s: ast.Assign) -> bool:
        v = s.value
        if isinstance(v, ast.Call):
            d = self.env.dotted(v.func) or ""
            if d == "cirq.Circuit":
                name = s.targets[0].id if isinstance(s.targets[0], ast.Name) else None
                if name is None:
                    raise Unresolvable("unsupported circuit target")
                ops = []
                for a in v.args:
                    ops.extend(self._collect(self.eval_value(a.value if isinstance(a, ast.Starred) else a)))
                self.circuits[name] = ops
                self.order.append(name)
                self.env.vars[name] = Obj("ccircuit", {"key": name})
                return True
        try:
            val = self.eval_value(v)
        except Unresolvable:
            return False
        for t in s.targets:
            self.bind(t, val)
        return True

    def _circuit_name(self, node: ast.AST) -> str | None:
        if isinstance(node, ast.Name):
            v = self.env.vars.get(node.id)
            if isinstance(v, Obj) and v.kind == "ccircuit":
                return v.data["key"]
        return None

    def handle_augassign(self, s: ast.AugAssign) -> bool:
        name = self._circuit_name(s.target)
        if name and isinstance(s.op, ast.Add):
            self.circuits[name].extend(self._collect(self.eval_value(s.value)))
            return True
        return False

    def handle_call_stmt(self, call: ast.Call, line: int) -> bool:
        if isinstance(call.func, ast.Attribute):
            name = self._circuit_name(call.func.value)
            if name:
                if call.func.attr == "append":
                    for a in call.args:
                        self.circuits[name].extend(self._collect(self.eval_value(a)))
                    return True
                raise Unresolvable(f"Circuit.{call.func.attr}() is not representable in QSIR")
        return False

    def build_circuit(self) -> Circuit | None:
        if not self.order:
            return None
        best = max(self.order, key=lambda k: len(self.circuits[k]))
        ops = self.circuits[best]
        keys = sorted({q.data["key"] for op in ops for q in op[1]},
                      key=lambda k: (0, k[1]) if k[0] == "line" else ((1, k[1], k[2]) if k[0] == "grid" else (2, k[1])))
        index = {k: i for i, k in enumerate(keys)}
        if any(k[0] != "line" for k in keys) or (keys and [k[1] for k in keys] != list(range(len(keys)))):
            self.res.assumptions.append("Cirq qubits were mapped to QSIR indices in Cirq's sorted qubit order: " +
                                        ", ".join(f"{k[-1] if len(k) == 2 else k[1:]}→{i}" for k, i in index.items()))
        c = Circuit(num_qubits=max(len(keys), 1), name=best)
        c.registers.append(Register("q", "qubit", 0, c.num_qubits))
        for gate, qs, params, key, line in ops:
            qi = [index[q.data["key"]] for q in qs]
            if gate == "measure":
                if key not in self.meas_keys:
                    start = c.num_clbits
                    self.meas_keys[key] = list(range(start, start + len(qi)))
                    c.num_clbits += len(qi)
                    c.registers.append(Register(str(key), "clbit", start, len(qi)))
                bits = self.meas_keys[key]
                if len(bits) != len(qi):
                    raise Unresolvable(f"measurement key '{key}' reused with a different size")
                for q, b in zip(qi, bits):
                    c.add("measure", [q], clbits=[b], source_line=line)
            else:
                c.add(gate, qi, params=params, source_line=line)
        if self.meas_keys:
            self.res.assumptions.append("Cirq measurement keys become classical registers; Q-Studio prints "
                                        "bitstrings little-endian (first measured qubit of a key is the right-most bit), "
                                        "whereas Cirq histograms treat it as the most significant bit.")
        if self.exponent_used:
            self.res.degrade("equivalent")
            self.res.assumptions.append("cirq.X**t / cirq.Y**t were mapped to RX(πt) / RY(πt); they differ only "
                                        "by a global phase.")
        return c


# ==================================================================== PennyLane
_PL_GATES: dict[str, tuple[str, int, int]] = {
    "Hadamard": ("h", 0, 1), "PauliX": ("x", 0, 1), "PauliY": ("y", 0, 1), "PauliZ": ("z", 0, 1),
    "X": ("x", 0, 1), "Y": ("y", 0, 1), "Z": ("z", 0, 1), "H": ("h", 0, 1),
    "S": ("s", 0, 1), "T": ("t", 0, 1), "SX": ("sx", 0, 1), "Identity": ("id", 0, 1),
    "RX": ("rx", 1, 1), "RY": ("ry", 1, 1), "RZ": ("rz", 1, 1), "PhaseShift": ("p", 1, 1),
    "U3": ("u", 3, 1), "CNOT": ("cx", 0, 2), "CY": ("cy", 0, 2), "CZ": ("cz", 0, 2), "CH": ("ch", 0, 2),
    "SWAP": ("swap", 0, 2), "ISWAP": ("iswap", 0, 2), "ECR": ("ecr", 0, 2), "CRX": ("crx", 1, 2),
    "CRY": ("cry", 1, 2), "CRZ": ("crz", 1, 2), "ControlledPhaseShift": ("cp", 1, 2), "CPhase": ("cp", 1, 2),
    "IsingXX": ("rxx", 1, 2), "IsingYY": ("ryy", 1, 2), "IsingZZ": ("rzz", 1, 2),
    "Toffoli": ("ccx", 0, 3), "CSWAP": ("cswap", 0, 3),
}
_PL_OBS = {"PauliZ": "Z", "PauliX": "X", "PauliY": "Y", "Identity": "I", "Z": "Z", "X": "X", "Y": "Y"}


class PennyLaneFrontEnd(_Base):
    framework = "pennylane"

    def __init__(self, src: str):
        super().__init__(src)
        self.devices: dict[str, dict] = {}
        self.qnodes: dict[str, tuple[ast.FunctionDef, str | None]] = {}
        self.ops: list = []
        self.measured_wires: list | None = None
        self.measurement_kind: str | None = None
        self.observables: list[dict] = []
        self.active: str | None = None
        self.call_bindings: dict[str, float] = {}
        self.wire_labels: list | None = None

    def _pl(self, node: ast.AST) -> str | None:
        d = self.env.dotted(node) or ""
        return d.split(".", 1)[1] if d.startswith("pennylane.") else None

    def handle_assign(self, s: ast.Assign) -> bool:
        v = s.value
        if isinstance(v, ast.Call) and self._pl(v.func) == "device":
            name = s.targets[0].id if isinstance(s.targets[0], ast.Name) else "dev"
            wires = self.env.eval(kwarg(v, "wires") if kwarg(v, "wires") is not None else v.args[1])
            shots_node = kwarg(v, "shots")
            shots = self.env.eval(shots_node) if shots_node is not None else None
            devname = self.env.eval(v.args[0]) if v.args else "default.qubit"
            labels = list(range(wires)) if isinstance(wires, int) else list(wires)
            self.devices[name] = {"name": devname, "wires": labels, "shots": shots}
            self.env.vars[name] = Obj("pldevice", {"key": name})
            return True
        return False

    def handle_function(self, f: ast.FunctionDef) -> None:
        dev = None
        for dec in f.decorator_list:
            call = dec if isinstance(dec, ast.Call) else None
            target = call.func if call else dec
            if self._pl(target) in ("qnode", "QNode"):
                if call and call.args and isinstance(call.args[0], ast.Name):
                    dev = call.args[0].id
                self.qnodes[f.name] = (f, dev)

    def stmt(self, s: ast.stmt) -> None:
        # Capture static call sites of QNodes for default parameter bindings.
        if isinstance(s, (ast.Expr, ast.Assign)):
            for n in ast.walk(s):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in self.qnodes:
                    f = self.qnodes[n.func.id][0]
                    for a, node in zip(f.args.args, n.args):
                        try:
                            val = self.env.eval(node)
                            if isinstance(val, (int, float)):
                                self.call_bindings.setdefault(a.arg, float(val))
                        except Unresolvable:
                            pass
        super().stmt(s)

    def after_walk(self) -> None:
        if not self.qnodes:
            return
        name, (f, dev) = next(iter(self.qnodes.items()))
        if len(self.qnodes) > 1:
            self.res.warnings.append({"line": None, "message": f"{len(self.qnodes)} QNodes found; using '{name}'."})
        self.active = name
        device = self.devices.get(dev or "") or (next(iter(self.devices.values())) if self.devices else None)
        if device is None:
            self.res.warnings.append({"line": f.lineno, "message": "No qml.device found; wires inferred from operations."})
        self.wire_labels = list(device["wires"]) if device else None
        self.device = device
        for a in f.args.args:
            self.env.vars[a.arg] = Symbol(a.arg)
        self.walk(f.body)

    def _wires(self, node: ast.AST | None) -> list[int]:
        if node is None:
            raise Unresolvable("missing wires argument")
        v = self.env.eval(node)
        vals = v if isinstance(v, list) else [v]
        out = []
        for w in vals:
            if self.wire_labels is not None:
                if w not in self.wire_labels:
                    raise Unresolvable(f"wire {w!r} is not on the device")
                out.append(self.wire_labels.index(w))
            elif isinstance(w, int):
                out.append(w)
            else:
                raise Unresolvable("wire labels require a device declaration")
        return out

    def handle_call_stmt(self, call: ast.Call, line: int) -> bool:
        if self.active is None:
            return False
        name = self._pl(call.func)
        if name is None and isinstance(call.func, ast.Call) and self._pl(call.func.func) == "adjoint":
            inner = self._pl(call.func.args[0]) if call.func.args else None
            adj = {"S": "sdg", "T": "tdg", "SX": "sxdg"}
            if inner in adj:
                self.ops.append((adj[inner], self._wires(kwarg(call, "wires") or call.args[0]), [], line))
                return True
            raise Unresolvable("qml.adjoint of this operation is kept as source only")
        if name is None:
            raise Unresolvable(f"'{ast.unparse(call.func)}' inside the QNode is not a recognised PennyLane operation")
        if name in _PL_GATES:
            gate, npar, nq = _PL_GATES[name]
            params = [param_value(self.env.eval(a)) for a in call.args[:npar]]
            wnode = kwarg(call, "wires") or (call.args[npar] if len(call.args) > npar else None)
            wires = self._wires(wnode)
            if len(wires) != nq or len(params) != npar:
                raise Unresolvable(f"qml.{name} called with unexpected arguments")
            self.ops.append((gate, wires, params, line))
            return True
        if name == "Rot":
            phi, theta, omega = (param_value(self.env.eval(a)) for a in call.args[:3])
            w = self._wires(kwarg(call, "wires") or call.args[3])
            for g, p in (("rz", phi), ("ry", theta), ("rz", omega)):
                self.ops.append((g, w, [p], line))
            return True
        if name == "Barrier":
            node = kwarg(call, "wires")
            self.ops.append(("barrier", self._wires(node) if node is not None else [], [], line))
            return True
        raise Unresolvable(f"qml.{name} is not representable in QSIR (templates, mid-circuit measurement "
                           f"and custom operations are preserved in source)")

    def handle_return(self, s: ast.Return) -> None:
        if self.active is None or s.value is None:
            return
        items = s.value.elts if isinstance(s.value, (ast.Tuple, ast.List)) else [s.value]
        for it in items:
            if isinstance(it, ast.ListComp):
                gen = it.generators[0]
                seq = self.env.eval(gen.iter)
                for v in seq:
                    self.bind(gen.target, v)
                    self._measurement(it.elt, s.lineno)
                continue
            self._measurement(it, s.lineno)

    def _measurement(self, node: ast.AST, line: int) -> None:
        if not isinstance(node, ast.Call):
            raise Unresolvable("QNode return value is not a measurement")
        name = self._pl(node.func)
        if name in ("probs", "counts", "sample"):
            wn = kwarg(node, "wires") or (node.args[0] if node.args else None)
            wires = self._wires(wn) if wn is not None else None
            self.measured_wires = wires
            self.measurement_kind = name
            return
        if name in ("expval", "var"):
            obs = node.args[0]
            factors = []
            stack = [obs]
            while stack:
                o = stack.pop()
                if isinstance(o, ast.BinOp) and isinstance(o.op, (ast.MatMult, ast.Mult)):
                    stack.extend([o.right, o.left])
                    continue
                if not isinstance(o, ast.Call) or self._pl(o.func) not in _PL_OBS:
                    raise Unresolvable("only Pauli-product observables are extracted")
                factors.append((_PL_OBS[self._pl(o.func)], self._wires(kwarg(o, "wires") or o.args[0])[0]))
            self.observables.append({"kind": name, "paulis": factors, "line": line})
            return
        if name == "state":
            self.measurement_kind = "state"
            return
        raise Unresolvable(f"qml.{name} measurement is not supported")

    def build_circuit(self) -> Circuit | None:
        if self.active is None:
            return None
        n = len(self.wire_labels) if self.wire_labels is not None else (max((max(o[1]) for o in self.ops if o[1]), default=0) + 1)
        c = Circuit(num_qubits=n, name=self.active)
        c.registers.append(Register("wires", "qubit", 0, n))
        for gate, wires, params, line in self.ops:
            c.add(gate, wires or list(range(n)), params=params, source_line=line)
        if self.measurement_kind in ("probs", "counts", "sample"):
            wires = self.measured_wires if self.measured_wires is not None else list(range(n))
            c.num_clbits = len(wires)
            c.registers.append(Register("m", "clbit", 0, len(wires)))
            for i, w in enumerate(wires):
                c.add("measure", [w], clbits=[i])
            self.res.assumptions.append("PennyLane orders probabilities/samples with the first listed wire as the "
                                        "most significant bit; Q-Studio bitstrings are little-endian (classical bit 0 "
                                        "right-most), so the same outcome prints reversed.")
        if self.observables:
            c.metadata["observables"] = self.observables
            self.res.assumptions.append("Expectation values are computed exactly from the simulator state "
                                        "(Pauli-product observables only).")
        free = sorted({a.arg for a in self.qnodes[self.active][0].args.args})
        if free:
            c.metadata["symbolic_parameters"] = free
            c.parameters = {k: v for k, v in self.call_bindings.items() if k in free}
            if self.call_bindings:
                self.res.assumptions.append("QNode arguments were bound from the first static call site: " +
                                            ", ".join(f"{k}={v:g}" for k, v in c.parameters.items()))
        if self.device:
            c.metadata["device"] = {k: v for k, v in self.device.items() if k != "wires"}
            if self.device.get("shots"):
                c.metadata["shots"] = self.device["shots"]
        return c


def parse_qiskit(src: str) -> ConversionResult:
    return QiskitFrontEnd(src).parse()


def parse_cirq(src: str) -> ConversionResult:
    return CirqFrontEnd(src).parse()


def parse_pennylane(src: str) -> ConversionResult:
    return PennyLaneFrontEnd(src).parse()


FRONTENDS: dict[str, Callable[[str], ConversionResult]] = {
    "qiskit": parse_qiskit, "cirq": parse_cirq, "pennylane": parse_pennylane,
}


def detect_framework(src: str) -> str | None:
    s = src
    if "OPENQASM" in s[:400]:
        return "openqasm"
    if "import pennylane" in s or "from pennylane" in s:
        return "pennylane"
    if "import cirq" in s or "from cirq" in s:
        return "cirq"
    if "qiskit" in s:
        return "qiskit"
    return None
