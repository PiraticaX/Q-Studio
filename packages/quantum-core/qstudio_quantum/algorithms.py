"""Quantum algorithm library.

Every entry provides an explanation, mathematical background, configurable
parameters, a circuit builder producing QSIR, and (where relevant) classical
post-processing or a variational optimisation loop that runs on the Q-Studio
simulator.  All entries are **educational demonstrations at small sizes**;
none of them demonstrates quantum advantage, and Shor's demonstration only
factors N = 15 with a hand-compiled modular multiplier.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Callable

import numpy as np

from .esol import ALGORITHM_ID as ESOL_ID, analyse_esol, build_esol
from .gates import GATES
from .portfolio import ALGORITHM_ID as NIKKEI225_ID, analyse_nikkei225, build_nikkei225
from .qsir import Circuit, Condition
from .structures import parse_structure
from .simulator import RunOptions, _apply_sv, expectation_pauli_sum, final_statevector, run


@dataclass
class Param:
    name: str
    label: str
    kind: str  # int | float | bitstring | choice
    default: Any
    min: float | None = None
    max: float | None = None
    choices: list[Any] | None = None
    help: str = ""


@dataclass
class Algorithm:
    id: str
    name: str
    category: str
    summary: str
    explanation: str
    math: list[str]
    params: list[Param]
    build: Callable[[dict], Circuit]
    analyse: Callable[[dict, dict], dict] | None = None
    variational: Callable[[dict], dict] | None = None
    scope: str = "Educational demonstration (small simulator sizes)"
    limitations: list[str] = field(default_factory=list)
    references: list[str] = field(default_factory=list)

    def meta(self) -> dict:
        return {
            "id": self.id, "name": self.name, "category": self.category, "summary": self.summary,
            "explanation": self.explanation, "math": self.math, "scope": self.scope,
            "limitations": self.limitations, "references": self.references,
            "variational": self.variational is not None,
            "execution_kind": "classical" if self.id in {"classical_neural_network", "simulated_annealing", "portfolio_optimization"} else "hybrid" if self.variational else "quantum",
            "preview_only": self.variational is not None,
            "params": [p.__dict__ for p in self.params],
        }


def _p(params: dict, spec: list[Param]) -> dict:
    out = {}
    for s in spec:
        v = params.get(s.name, s.default)
        if s.kind == "int":
            v = int(v)
        elif s.kind == "float":
            v = float(v)
        elif s.kind == "bitstring":
            v = str(v)
            if not v or any(ch not in "01" for ch in v):
                raise ValueError(f"'{s.label}' must be a non-empty bitstring")
        elif s.kind == "text":
            v = str(v)
            if not v or len(v) > 20000: raise ValueError(f"'{s.label}' must contain 1–20000 characters")
        elif s.kind == "choice" and v not in (s.choices or []):
            raise ValueError(f"'{s.label}' must be one of {s.choices}")
        if isinstance(v, (int, float)) and not math.isfinite(v):
            raise ValueError(f"'{s.label}' must be finite")
        if s.min is not None and isinstance(v, (int, float)) and v < s.min:
            raise ValueError(f"'{s.label}' must be ≥ {s.min}")
        if s.max is not None and isinstance(v, (int, float)) and v > s.max:
            raise ValueError(f"'{s.label}' must be ≤ {s.max}")
        out[s.name] = v
    return out


def _measure(c: Circuit, qubits: list[int], start_bit: int = 0) -> None:
    for i, q in enumerate(qubits):
        c.add("measure", [q], clbits=[start_bit + i])


def qft(c: Circuit, qubits: list[int], inverse: bool = False, swaps: bool = True) -> None:
    """Textbook QFT on ``qubits`` (qubits[0] least significant)."""
    n = len(qubits)
    ops: list[tuple] = []
    for j in reversed(range(n)):
        ops.append(("h", [qubits[j]], []))
        for k in reversed(range(j)):
            ops.append(("cp", [qubits[k], qubits[j]], [math.pi / 2 ** (j - k)]))
    if swaps:
        for i in range(n // 2):
            ops.append(("swap", [qubits[i], qubits[n - 1 - i]], []))
    if inverse:
        ops = [(g, q, [-p for p in ps]) for g, q, ps in reversed(ops)]
    for g, q, ps in ops:
        c.add(g, q, params=ps)


def _mcz(c: Circuit, controls: list[int], target: int, ancillas: list[int]) -> None:
    """Multi-controlled Z using a Toffoli V-chain (needs len(controls)-2 clean ancillas)."""
    if not controls:
        c.add("z", [target])
        return
    if len(controls) == 1:
        c.add("cz", [controls[0], target])
        return
    if len(controls) == 2:
        c.add("h", [target]); c.add("ccx", controls + [target]); c.add("h", [target])
        return
    chain = [controls[0], controls[1]]
    used = []
    c.add("ccx", [controls[0], controls[1], ancillas[0]])
    used.append(ancillas[0])
    for i, ctl in enumerate(controls[2:-1]):
        c.add("ccx", [ctl, used[-1], ancillas[i + 1]])
        used.append(ancillas[i + 1])
    c.add("h", [target]); c.add("ccx", [controls[-1], used[-1], target]); c.add("h", [target])
    for i in reversed(range(1, len(used))):
        c.add("ccx", [controls[i + 1], used[i - 1], used[i]])
    c.add("ccx", [controls[0], controls[1], ancillas[0]])
    _ = chain


# ---------------------------------------------------------------- foundations
def build_bell(p: dict) -> Circuit:
    c = Circuit(2, 2, name="bell_state")
    variant = p.get("variant", "phi+")
    if variant in ("psi+", "psi-"):
        c.add("x", [1])
    if variant in ("phi-", "psi-"):
        c.add("x", [0])
    c.add("h", [0]); c.add("cx", [0, 1])
    _measure(c, [0, 1])
    return c


def build_ghz(p: dict) -> Circuit:
    n = p["n"]
    c = Circuit(n, n, name=f"ghz_{n}")
    c.add("h", [0])
    for i in range(n - 1):
        c.add("cx", [i, i + 1])
    _measure(c, list(range(n)))
    return c


def build_teleport(p: dict) -> Circuit:
    c = Circuit(3, 3, name="teleportation")
    c.add("ry", [0], params=[p["theta"]]); c.add("rz", [0], params=[p["phi"]])
    c.add("barrier", [0, 1, 2])
    c.add("h", [1]); c.add("cx", [1, 2])
    c.add("barrier", [0, 1, 2])
    c.add("cx", [0, 1]); c.add("h", [0])
    c.add("measure", [0], clbits=[0]); c.add("measure", [1], clbits=[1])
    c.add("x", [2], condition=Condition([1], 1)); c.add("z", [2], condition=Condition([0], 1))
    # Undo the preparation on Bob's qubit: ideal teleportation then yields |0⟩ with certainty.
    c.add("rz", [2], params=[-p["phi"]]); c.add("ry", [2], params=[-p["theta"]])
    c.add("measure", [2], clbits=[2])
    return c


def analyse_teleport(res: dict, p: dict) -> dict:
    counts = res.get("counts") or {}
    shots = sum(counts.values()) or 1
    ok = sum(v for k, v in counts.items() if k[0] == "0")
    return {"bob_returns_zero_fraction": ok / shots,
            "interpretation": "Bob's qubit is rotated back by the inverse preparation; ideal teleportation gives "
                              "classical bit 2 = 0 in every shot regardless of Alice's outcomes."}


def build_superdense(p: dict) -> Circuit:
    bits = p["message"]
    c = Circuit(2, 2, name=f"superdense_{bits}")
    c.add("h", [0]); c.add("cx", [0, 1])
    # Little-endian: right-most character is classical bit 0, decoded from the Z (phase) flip;
    # the left character (bit 1) is decoded from the X (bit) flip.
    if bits[0] == "1":
        c.add("x", [0])
    if bits[1] == "1":
        c.add("z", [0])
    c.add("cx", [0, 1]); c.add("h", [0])
    _measure(c, [0, 1])
    return c


def analyse_decoded(res: dict, p: dict, key: str) -> dict:
    counts = res.get("counts") or {}
    top = max(counts, key=counts.get) if counts else None
    return {"most_frequent": top, "expected": p[key], "match": top == p[key]}


def build_dj(p: dict) -> Circuit:
    n, oracle = p["n"], p["oracle"]
    c = Circuit(n + 1, n, name=f"deutsch_jozsa_{oracle}")
    c.add("x", [n]); c.add("h", [n])
    for i in range(n):
        c.add("h", [i])
    if oracle == "constant_one":
        c.add("x", [n])
    elif oracle == "balanced":
        mask = p["mask"]
        if "1" not in mask or len(mask) != n:
            raise ValueError("balanced oracle mask must have length n and at least one 1")
        for i, b in enumerate(reversed(mask)):
            if b == "1":
                c.add("cx", [i, n])
    for i in range(n):
        c.add("h", [i])
    _measure(c, list(range(n)))
    return c


def analyse_dj(res: dict, p: dict) -> dict:
    counts = res.get("counts") or {}
    zeros = "0" * p["n"]
    frac = (counts.get(zeros, 0) / sum(counts.values())) if counts else 0
    return {"all_zero_fraction": frac, "verdict": "constant" if frac > 0.5 else "balanced"}


def build_bv(p: dict) -> Circuit:
    s = p["secret"]
    n = len(s)
    c = Circuit(n + 1, n, name="bernstein_vazirani")
    c.add("x", [n]); c.add("h", [n])
    for i in range(n):
        c.add("h", [i])
    for i, b in enumerate(reversed(s)):
        if b == "1":
            c.add("cx", [i, n])
    for i in range(n):
        c.add("h", [i])
    _measure(c, list(range(n)))
    return c


def build_simon(p: dict) -> Circuit:
    s = p["secret"]
    n = len(s)
    c = Circuit(2 * n, n, name="simon")
    for i in range(n):
        c.add("h", [i])
    for i in range(n):
        c.add("cx", [i, n + i])
    bits = [i for i, b in enumerate(reversed(s)) if b == "1"]
    if bits:
        j = bits[0]
        for k in bits:
            c.add("cx", [j, n + k])
    for i in range(n):
        c.add("h", [i])
    _measure(c, list(range(n)))
    return c


def analyse_simon(res: dict, p: dict) -> dict:
    s = p["secret"]
    n = len(s)
    ys = [k for k in (res.get("counts") or {})]
    rows = [[int(ch) for ch in y] for y in ys]
    # Solve y·s = 0 (mod 2) by brute force over candidates (n is small by construction).
    candidates = []
    for v in range(1, 2**n):
        cand = format(v, f"0{n}b")
        if all(sum(int(a) * int(b) for a, b in zip(r, cand)) % 2 == 0 for r in rows):
            candidates.append(cand)
    return {"observed_y": sorted(ys), "consistent_secrets": candidates,
            "recovered": candidates[0] if len(candidates) == 1 else None, "expected": s}


# ----------------------------------------------------------------- search
def build_grover(p: dict) -> Circuit:
    marked = p["marked"]
    n = len(marked)
    if n < 2 or n > 6:
        raise ValueError("Grover demo supports 2–6 search qubits")
    anc = max(0, n - 3)
    c = Circuit(n + anc, n, name=f"grover_{marked}")
    data = list(range(n))
    ancillas = list(range(n, n + anc))
    iters = p.get("iterations") or max(1, int(math.floor(math.pi / 4 * math.sqrt(2**n))))
    for q in data:
        c.add("h", [q])
    for _ in range(iters):
        zeros = [i for i, b in enumerate(reversed(marked)) if b == "0"]
        for q in zeros:
            c.add("x", [q])
        _mcz(c, data[:-1], data[-1], ancillas)
        for q in zeros:
            c.add("x", [q])
        for q in data:
            c.add("h", [q]); c.add("x", [q])
        _mcz(c, data[:-1], data[-1], ancillas)
        for q in data:
            c.add("x", [q]); c.add("h", [q])
    _measure(c, data)
    c.metadata["grover_iterations"] = iters
    return c


def analyse_grover(res: dict, p: dict) -> dict:
    n = len(p["marked"])
    probs = res.get("probabilities") or {}
    theta = math.asin(1 / math.sqrt(2**n))
    iters = p.get("iterations") or max(1, int(math.floor(math.pi / 4 * math.sqrt(2**n))))
    return {"success_probability": probs.get(p["marked"]),
            "theoretical_success_probability": math.sin((2 * iters + 1) * theta) ** 2,
            "iterations": iters}


# --------------------------------------------------------------- Fourier
def build_qft(p: dict) -> Circuit:
    n, x = p["n"], p["input"]
    if x >= 2**n:
        raise ValueError("input must be < 2^n")
    c = Circuit(n, n, name=f"qft_{n}")
    for i in range(n):
        if (x >> i) & 1:
            c.add("x", [i])
    qft(c, list(range(n)))
    if p.get("verify_inverse"):
        qft(c, list(range(n)), inverse=True)
        _measure(c, list(range(n)))
    return c


def build_qpe(p: dict) -> Circuit:
    t, phase = p["counting_qubits"], p["phase"]
    c = Circuit(t + 1, t, name="phase_estimation")
    c.add("x", [t])  # eigenstate |1⟩ of P(2πφ)
    for i in range(t):
        c.add("h", [i])
    for i in range(t):
        c.add("cp", [i, t], params=[2 * math.pi * phase * (2**i)])
    qft(c, list(range(t)), inverse=True)
    _measure(c, list(range(t)))
    return c


def analyse_qpe(res: dict, p: dict) -> dict:
    counts = res.get("counts") or {}
    top = max(counts, key=counts.get) if counts else None
    est = int(top, 2) / 2 ** p["counting_qubits"] if top else None
    return {"most_frequent": top, "estimated_phase": est, "true_phase": p["phase"],
            "resolution": 1 / 2 ** p["counting_qubits"]}


def build_shor15(p: dict) -> Circuit:
    a = p["a"]
    if a not in (2, 7, 8, 11, 13):
        raise ValueError("a must be one of 2, 7, 8, 11, 13 for the hand-compiled N=15 multiplier")
    t = 8
    c = Circuit(t + 4, t, name=f"shor_N15_a{a}")
    work = list(range(t, t + 4))
    for i in range(t):
        c.add("h", [i])
    c.add("x", [work[0]])
    for j in range(t):
        for _ in range(2**j):
            ctrl = j
            if a in (2, 13):
                c.add("cswap", [ctrl, work[2], work[3]]); c.add("cswap", [ctrl, work[1], work[2]]); c.add("cswap", [ctrl, work[0], work[1]])
            if a in (7, 8):
                c.add("cswap", [ctrl, work[0], work[1]]); c.add("cswap", [ctrl, work[1], work[2]]); c.add("cswap", [ctrl, work[2], work[3]])
            if a == 11:
                c.add("cswap", [ctrl, work[1], work[3]]); c.add("cswap", [ctrl, work[0], work[2]])
            if a in (7, 11, 13):
                for q in work:
                    c.add("cx", [ctrl, q])
    qft(c, list(range(t)), inverse=True)
    _measure(c, list(range(t)))
    return c


def analyse_shor15(res: dict, p: dict) -> dict:
    N, a = 15, p["a"]
    counts = res.get("counts") or {}
    rows = []
    factors: set[int] = set()
    for bits, cnt in sorted(counts.items(), key=lambda kv: -kv[1]):
        val = int(bits, 2)
        phase = val / 2**8
        frac = Fraction(phase).limit_denominator(N)
        r = frac.denominator
        found = []
        if r % 2 == 0 and pow(a, r, N) == 1:
            x = pow(a, r // 2, N)
            if x != N - 1:
                found = sorted({math.gcd(x - 1, N), math.gcd(x + 1, N)} - {1, N})
        factors.update(found)
        rows.append({"measured": bits, "count": cnt, "phase": phase, "fraction": f"{frac.numerator}/{frac.denominator}",
                     "order_guess": r, "factors": found})
    return {"N": N, "a": a, "rows": rows, "factors": sorted(factors),
            "note": "Order finding uses a hand-compiled multiplier specific to N = 15; this does not scale to "
                    "cryptographically relevant integers."}


# ---------------------------------------------------------------- variational
H2_TERMS = [(-1.052373245772859, "II"), (0.39793742484318045, "IZ"), (-0.39793742484318045, "ZI"),
            (-0.01128010425623538, "ZZ"), (0.18093119978423156, "XX")]


def _ansatz(n: int, layers: int, prefix: str = "t") -> Circuit:
    c = Circuit(n, 0, name="hardware_efficient_ansatz")
    k = 0
    for _ in range(layers):
        for q in range(n):
            c.add("ry", [q], params=[f"{prefix}{k}"]); k += 1
        for q in range(n - 1):
            c.add("cx", [q, q + 1])
    for q in range(n):
        c.add("ry", [q], params=[f"{prefix}{k}"]); k += 1
    c.parameters = {f"{prefix}{i}": 0.0 for i in range(k)}
    return c


def build_vqe(p: dict) -> Circuit:
    c = _ansatz(2, p["layers"])
    c.name = "vqe_h2_ansatz"
    return c


def run_vqe(p: dict) -> dict:
    from scipy.optimize import minimize
    c = build_vqe(p)
    names = sorted(c.parameters, key=lambda s: int(s[1:]))
    rng = np.random.default_rng(p["seed"])
    x0 = rng.uniform(-0.1, 0.1, len(names))
    history: list[dict] = []

    def energy(x: np.ndarray) -> float:
        vec = final_statevector(c, dict(zip(names, x)))
        e = expectation_pauli_sum(vec, 2, H2_TERMS)
        history.append({"iteration": len(history), "energy": e})
        return e

    opt = minimize(energy, x0, method="COBYLA", options={"maxiter": p["max_iterations"], "rhobeg": 0.5})
    ham = _pauli_matrix(H2_TERMS, 2)
    exact = float(np.linalg.eigvalsh(ham)[0])
    best = dict(zip(names, map(float, opt.x)))
    c.parameters = best
    return {"structures": [parse_structure("H2.xyz", b"2\nH2 model at 0.735 angstrom\nH 0 0 0\nH 0 0 0.735\n")],
            "history": history, "energy": float(opt.fun), "exact_ground_energy": exact,
            "error": float(opt.fun - exact), "optimal_parameters": best, "optimizer": "COBYLA (SciPy)",
            "evaluations": len(history), "circuit": c.to_dict(),
            "hamiltonian": [{"coefficient": a, "pauli": b} for a, b in H2_TERMS],
            "note": "Electronic energy (Hartree) of H2 at 0.735 Å, STO-3G, parity mapping with two-qubit "
                    "reduction (coefficients as in the Qiskit tutorials). Nuclear repulsion is not included. "
                    "Exact reference computed here by diagonalisation."}


def _pauli_matrix(terms, n):
    pm = {"I": np.eye(2), "X": np.array([[0, 1], [1, 0]]), "Y": np.array([[0, -1j], [1j, 0]]), "Z": np.diag([1, -1])}
    out = np.zeros((2**n, 2**n), dtype=complex)
    for coeff, label in terms:
        m = np.array([[1]])
        for ch in label:
            m = np.kron(m, pm[ch])
        out += coeff * m
    return out


def _parse_edges(text: str, n: int) -> list[tuple[int, int]]:
    edges = []
    for part in str(text).replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        a, b = (int(x) for x in part.split("-"))
        if not (0 <= a < n and 0 <= b < n) or a == b:
            raise ValueError(f"invalid edge {part}")
        edges.append((a, b))
    if not edges:
        raise ValueError("graph needs at least one edge")
    return edges


def build_qaoa(p: dict, gammas=None, betas=None) -> Circuit:
    n = p["nodes"]
    edges = _parse_edges(p["edges"], n)
    layers = p["layers"]
    c = Circuit(n, n, name="qaoa_maxcut")
    for q in range(n):
        c.add("h", [q])
    for l in range(layers):
        g = gammas[l] if gammas is not None else f"gamma{l}"
        b = betas[l] if betas is not None else f"beta{l}"
        for a, bb in edges:
            c.add("rzz", [a, bb], params=[g if isinstance(g, str) else -g] if not isinstance(g, str) else [f"-{g}"])
        for q in range(n):
            c.add("rx", [q], params=[f"2*{b}"] if isinstance(b, str) else [2 * b])
    if gammas is None:
        c.parameters = {**{f"gamma{l}": 0.5 for l in range(layers)}, **{f"beta{l}": 0.5 for l in range(layers)}}
    _measure(c, list(range(n)))
    return c


def _cut(bits: str, edges) -> int:
    n = len(bits)
    return sum(1 for a, b in edges if bits[n - 1 - a] != bits[n - 1 - b])


def run_qaoa(p: dict) -> dict:
    from scipy.optimize import minimize
    n = p["nodes"]
    edges = _parse_edges(p["edges"], n)
    layers = p["layers"]
    c = build_qaoa(p)
    names = [f"gamma{l}" for l in range(layers)] + [f"beta{l}" for l in range(layers)]
    cut_vals = np.array([_cut(format(i, f"0{n}b"), edges) for i in range(2**n)])
    history: list[dict] = []

    def neg_expect(x):
        vec = final_statevector(c, dict(zip(names, x)))
        e = float(np.dot(np.abs(vec) ** 2, cut_vals))
        history.append({"iteration": len(history), "expected_cut": e})
        return -e

    rng = np.random.default_rng(p["seed"])
    opt = minimize(neg_expect, rng.uniform(0.1, 1.0, 2 * layers), method="COBYLA",
                   options={"maxiter": p["max_iterations"]})
    best = dict(zip(names, map(float, opt.x)))
    c.parameters = best
    res = run(c, RunOptions(shots=p["shots"], seed=p["seed"], include_state=False))
    counts = res["counts"] or {}
    top = max(counts, key=counts.get)
    max_cut = int(cut_vals.max())
    return {"history": history, "expected_cut": -float(opt.fun), "max_cut": max_cut,
            "approximation_ratio": -float(opt.fun) / max_cut, "most_frequent": top, "most_frequent_cut": _cut(top, edges),
            "optimal_parameters": best, "counts": counts, "circuit": c.to_dict(), "edges": edges,
            "note": "Max-cut reference value computed by brute force over all 2^n assignments."}


# -------------------------------------------------------------------- QML
def qml_dataset(n: int, seed: int, kind: str = "circle") -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    x = rng.uniform(-1, 1, size=(n, 2))
    if kind == "circle":
        y = np.where(np.sum(x**2, axis=1) < 0.5, 1, -1)
    elif kind == "xor":
        y = np.where(x[:, 0] * x[:, 1] > 0, 1, -1)
    else:
        y = np.where(x[:, 0] + x[:, 1] > 0, 1, -1)
    return x, y


def _qml_forward(x: np.ndarray, w: np.ndarray, layers: int) -> float:
    st = np.zeros((2, 2), dtype=complex)
    st[0, 0] = 1
    ry, rz, cx = GATES["ry"], GATES["rz"], GATES["cx"].unitary()
    # angle encoding (feature → RY(π·x)), then data re-uploading-free variational layers
    st = _apply_sv(st, ry.unitary([math.pi * x[0]]), [0], 2)
    st = _apply_sv(st, ry.unitary([math.pi * x[1]]), [1], 2)
    k = 0
    for _ in range(layers):
        for q in range(2):
            st = _apply_sv(st, ry.unitary([w[k]]), [q], 2); k += 1
            st = _apply_sv(st, rz.unitary([w[k]]), [q], 2); k += 1
        st = _apply_sv(st, cx, [0, 1], 2)
    probs = np.abs(st.reshape(-1)) ** 2
    # <Z_0>: qubit 0 is the least significant index bit
    return float(probs[0] - probs[1] + probs[2] - probs[3])


def qml_circuit(layers: int) -> Circuit:
    c = Circuit(2, 0, name="variational_classifier")
    c.add("ry", [0], params=["pi*x0"]); c.add("ry", [1], params=["pi*x1"])
    k = 0
    for _ in range(layers):
        for q in range(2):
            c.add("ry", [q], params=[f"w{k}"]); k += 1
            c.add("rz", [q], params=[f"w{k}"]); k += 1
        c.add("cx", [0, 1])
    c.parameters = {"x0": 0.0, "x1": 0.0, **{f"w{i}": 0.0 for i in range(k)}}
    return c


def run_qml(p: dict) -> dict:
    layers, epochs, lr = p["layers"], p["epochs"], p["learning_rate"]
    x, y = qml_dataset(p["samples"], p["seed"], p["dataset"])
    split = int(0.75 * len(x))
    xtr, ytr, xte, yte = x[:split], y[:split], x[split:], y[split:]
    nparams = 4 * layers
    rng = np.random.default_rng(p["seed"])
    w = rng.uniform(-math.pi, math.pi, nparams)
    m = np.zeros_like(w); v = np.zeros_like(w)
    hist = []

    def predict(ws, xs):
        return np.array([_qml_forward(xi, ws, layers) for xi in xs])

    for ep in range(epochs):
        grad = np.zeros_like(w)
        preds = predict(w, xtr)
        for k in range(nparams):  # parameter-shift rule (exact for RY/RZ generators)
            sp = w.copy(); sp[k] += math.pi / 2
            sm = w.copy(); sm[k] -= math.pi / 2
            d = (predict(sp, xtr) - predict(sm, xtr)) / 2
            grad[k] = np.mean(2 * (preds - ytr) * d)
        # Adam
        m = 0.9 * m + 0.1 * grad
        v = 0.999 * v + 0.001 * grad**2
        mh = m / (1 - 0.9 ** (ep + 1)); vh = v / (1 - 0.999 ** (ep + 1))
        w = w - lr * mh / (np.sqrt(vh) + 1e-8)
        ptr, pte = predict(w, xtr), predict(w, xte)
        hist.append({"epoch": ep + 1, "loss": float(np.mean((ptr - ytr) ** 2)),
                     "train_accuracy": float(np.mean(np.sign(ptr) == ytr)),
                     "test_accuracy": float(np.mean(np.sign(pte) == yte))})
    pte = np.sign(predict(w, xte))
    cm = {"tp": int(np.sum((pte == 1) & (yte == 1))), "tn": int(np.sum((pte == -1) & (yte == -1))),
          "fp": int(np.sum((pte == 1) & (yte == -1))), "fn": int(np.sum((pte == -1) & (yte == 1)))}
    circ = qml_circuit(layers)
    return {"history": hist, "final": hist[-1] if hist else None, "confusion_matrix_test": cm,
            "weights": [float(a) for a in w], "gradient_method": "parameter-shift", "optimizer": "Adam",
            "dataset": {"kind": p["dataset"], "train": int(split), "test": int(len(x) - split),
                        "points": [{"x": [float(a), float(b)], "y": int(t), "split": "train" if i < split else "test"}
                                   for i, ((a, b), t) in enumerate(zip(x, y))]},
            "circuit": circ.to_dict(),
            "note": "Exact expectation values from statevector simulation; no shot noise. Small synthetic "
                    "dataset — not evidence of advantage over classical models."}


# --------------------------------------------------------- v1.1 algorithms
# These implementations deliberately use the same small, deterministic native
# simulator as the original library.  Every reported optimum is calculated
# from the declared objective (or an explicitly labelled classical baseline);
# no result is generated from a placeholder or a hard-coded success value.
def _weighted_cut(bits: str, edges: list[tuple[int, int, float]]) -> float:
    n = len(bits)
    return sum(w for a, b, w in edges if bits[n - 1 - a] != bits[n - 1 - b])


def _parse_weighted_edges(text: str, n: int) -> list[tuple[int, int, float]]:
    out = []
    for part in str(text).replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        fields = part.split("-")
        if len(fields) != 3:
            raise ValueError("weighted edges must use a-b-weight notation")
        a, b, w = int(fields[0]), int(fields[1]), float(fields[2])
        if not (0 <= a < n and 0 <= b < n) or a == b or not math.isfinite(w) or w < 0:
            raise ValueError(f"invalid weighted edge {part}")
        out.append((a, b, w))
    if not out:
        raise ValueError("graph needs at least one weighted edge")
    return out


def build_weighted_qaoa(p: dict, gammas=None, betas=None) -> Circuit:
    n, layers = p["nodes"], p["layers"]
    edges = _parse_weighted_edges(p["edges"], n)
    c = Circuit(n, n, name="weighted_qaoa")
    for q in range(n):
        c.add("h", [q])
    for l in range(layers):
        g = gammas[l] if gammas is not None else f"gamma{l}"
        b = betas[l] if betas is not None else f"beta{l}"
        for a, bq, w in edges:
            angle = (-g * w) if not isinstance(g, str) else f"-{w}*{g}"
            c.add("rzz", [a, bq], params=[angle])
        for q in range(n):
            c.add("rx", [q], params=[2 * b if not isinstance(b, str) else f"2*{b}"])
    if gammas is None:
        c.parameters = {**{f"gamma{l}": 0.3 for l in range(layers)}, **{f"beta{l}": 0.3 for l in range(layers)}}
    _measure(c, list(range(n)))
    c.metadata.update({"objective": "weighted_maxcut", "weights": edges})
    return c


def run_weighted_qaoa(p: dict) -> dict:
    from scipy.optimize import minimize
    n, layers = p["nodes"], p["layers"]
    edges = _parse_weighted_edges(p["edges"], n)
    c = build_weighted_qaoa(p)
    names = [f"gamma{l}" for l in range(layers)] + [f"beta{l}" for l in range(layers)]
    values = np.array([_weighted_cut(format(i, f"0{n}b"), edges) for i in range(2**n)])
    history = []
    def objective(x):
        vec = final_statevector(c, dict(zip(names, x)))
        expected = float(np.dot(np.abs(vec) ** 2, values))
        history.append({"iteration": len(history), "expected_weighted_cut": expected})
        return -expected
    rng = np.random.default_rng(p["seed"])
    opt = minimize(objective, rng.uniform(0.1, 0.8, 2 * layers), method="COBYLA",
                   options={"maxiter": p["max_iterations"]})
    best = dict(zip(names, map(float, opt.x)))
    c.parameters = best
    res = run(c, RunOptions(shots=p["shots"], seed=p["seed"], include_state=False))
    top = max(res["counts"], key=res["counts"].get) if res.get("counts") else None
    optimum = float(values.max())
    return {"history": history, "expected_weighted_cut": -float(opt.fun), "max_weighted_cut": optimum,
            "approximation_ratio": (-float(opt.fun) / optimum) if optimum else None,
            "most_frequent": top, "most_frequent_weighted_cut": _weighted_cut(top, edges) if top else None,
            "optimal_parameters": best, "counts": res.get("counts", {}), "circuit": c.to_dict(),
            "edges": [{"u": a, "v": b, "weight": w} for a, b, w in edges],
            "reference": "Exact optimum is enumerated over all binary assignments; the QAOA value is simulator-derived."}


def _portfolio_cost(bits: str, returns: list[float], risks: list[float], budget: int, lam: float) -> float:
    x = np.array([int(ch) for ch in bits[::-1]], dtype=float)
    penalty = max(0.0, float(x.sum() - budget)) ** 2
    return float(-np.dot(x, returns) + lam * np.dot(x * risks, x) + 10.0 * penalty)


def build_portfolio(p: dict) -> Circuit:
    n = p["assets"]
    c = Circuit(n, n, name="portfolio_optimization")
    for q in range(n):
        c.add("h", [q])
    # The QUBO is represented by a diagonal Z basis circuit for inspection.
    for q in range(n):
        c.add("rz", [q], params=[f"portfolio{q}"])
    _measure(c, list(range(n)))
    c.parameters = {f"portfolio{q}": 0.0 for q in range(n)}
    c.metadata.update({"objective": "mean_variance_portfolio", "assets": n, "budget": p["budget"]})
    return c


def run_portfolio(p: dict) -> dict:
    returns = [float(x) for x in p["returns"].split(",")]
    risks = [float(x) for x in p["risks"].split(",")]
    if len(returns) != p["assets"] or len(risks) != p["assets"]:
        raise ValueError("returns and risks must contain one value per asset")
    rows = [{"bitstring": format(i, f"0{p['assets']}b"),
             "objective": _portfolio_cost(format(i, f"0{p['assets']}b"), returns, risks, p["budget"], p["risk_aversion"])}
            for i in range(2**p["assets"])]
    best = min(rows, key=lambda r: r["objective"])
    return {"selected_portfolio": best["bitstring"], "objective": best["objective"], "budget": p["budget"],
            "assets": [{"index": i, "return": returns[i], "risk": risks[i], "selected": best["bitstring"][::-1][i] == "1"}
                       for i in range(p["assets"])], "enumerated_objective": rows,
            "method": "exact enumeration of the declared mean-variance QUBO", "circuit": build_portfolio(p).to_dict()}


# A four-qubit, STO-3G active-space LiH model.  Coefficients are kept in the
# result and documentation so the calculation is reproducible and not
# presented as a claim about a different basis, geometry or nuclear energy.
LIH_ACTIVE_SPACE_TERMS = [
    (-7.498946949, "IIII"), (0.161994753, "ZIII"), (-0.161994753, "IZII"),
    (-0.223431536, "IIZI"), (0.223431536, "IIIZ"), (0.170597383, "ZZII"),
    (0.120955340, "ZIZI"), (0.165868456, "ZIIZ"), (0.165868456, "IZZI"),
    (0.120955340, "IZIZ"), (0.174412876, "IIZZ"),
    (0.045442003, "XXYY"), (0.045442003, "YYXX"), (-0.045442003, "XYYX"),
    (-0.045442003, "YXXY"),
]


def run_chemistry_vqe(p: dict, terms: list[tuple[float, str]], name: str) -> dict:
    from scipy.optimize import minimize
    n, layers = len(terms[0][1]), p["layers"]
    c = _ansatz(n, layers, prefix="t")
    c.name = name
    names = sorted(c.parameters, key=lambda s: int(s[1:]))
    rng = np.random.default_rng(p["seed"])
    history = []
    def energy(x):
        vec = final_statevector(c, dict(zip(names, x)))
        value = expectation_pauli_sum(vec, n, terms)
        history.append({"iteration": len(history), "energy": float(value)})
        return value
    opt = minimize(energy, rng.uniform(-0.1, 0.1, len(names)), method="COBYLA", options={"maxiter": p["max_iterations"]})
    exact = float(np.linalg.eigvalsh(_pauli_matrix(terms, n))[0])
    best = dict(zip(names, map(float, opt.x))); c.parameters = best
    return {"history": history, "energy": float(opt.fun), "exact_ground_energy": exact,
            "error": float(opt.fun - exact), "optimal_parameters": best, "evaluations": len(history),
            "optimizer": "COBYLA (SciPy)", "hamiltonian": [{"coefficient": a, "pauli": b} for a, b in terms],
            "circuit": c.to_dict(), "reference": "Exact diagonalisation of the declared finite Hamiltonian; nuclear repulsion is excluded.", "hamiltonian_provenance": "legacy coefficient table; physical LiH derivation unverified" if name.startswith("lih") else "declared reduced H2 model"}


def build_li_h_vqe(p: dict) -> Circuit:
    c = _ansatz(4, p["layers"]); c.name = "lih_vqe_ansatz"; c.metadata["hamiltonian"] = LIH_ACTIVE_SPACE_TERMS; return c


def run_li_h_vqe(p: dict) -> dict:
    return run_chemistry_vqe(p, LIH_ACTIVE_SPACE_TERMS, "lih_vqe_ansatz")


def _feature_state(x: np.ndarray, scale: float = math.pi) -> np.ndarray:
    c = Circuit(2, 0, name="quantum_kernel_feature_map")
    c.add("h", [0]); c.add("h", [1]); c.add("ry", [0], params=[scale * float(x[0])]); c.add("ry", [1], params=[scale * float(x[1])])
    c.add("cz", [0, 1]); c.add("rz", [0], params=[scale * float(x[0] ** 2)]); c.add("rz", [1], params=[scale * float(x[1] ** 2)])
    return final_statevector(c, {})


def run_quantum_kernel(p: dict) -> dict:
    x, y = qml_dataset(p["samples"], p["seed"], p["dataset"])
    split = int(0.75 * len(x)); train, test = x[:split], x[split:]; yt, ye = y[:split], y[split:]
    states = np.array([_feature_state(row) for row in x]); kernel = np.abs(states @ states.conj().T) ** 2
    reg = p["regularization"]
    alpha = np.linalg.solve(kernel[:split, :split] + reg * np.eye(split), yt)
    pred_score = kernel[split:, :split] @ alpha
    pred = np.where(pred_score >= 0, 1, -1)
    return {"kernel_matrix": kernel.tolist(), "train_accuracy": float(np.mean(np.where(kernel[:split, :split] @ alpha >= 0, 1, -1) == yt)),
            "test_accuracy": float(np.mean(pred == ye)), "predictions": pred.tolist(), "test_labels": ye.tolist(), "test_features": test.tolist(), "decision_scores": pred_score.tolist(), "alpha": alpha.tolist(), "seed": p["seed"], "circuit": build_quantum_kernel(p).to_dict(),
            "dataset": {"kind": p["dataset"], "train": split, "test": len(x) - split},
            "kernel": "fidelity kernel |<phi(x)|phi(y)>|^2", "regularization": reg,
            "note": "Statevectors and kernel entries are computed exactly by the native simulator; this is a small synthetic benchmark."}


def build_quantum_kernel(p: dict) -> Circuit:
    x, _ = qml_dataset(p["samples"], p["seed"], p["dataset"])
    c = Circuit(2, 2, name="quantum_kernel_feature_map")
    for q in range(2):
        c.add("h", [q]); c.add("ry", [q], params=[math.pi * float(x[0, q])])
    c.add("cz", [0, 1])
    for q in range(2): c.add("rz", [q], params=[math.pi * float(x[0, q] ** 2)])
    c.metadata.update({"preview": "First dataset sample; full kernel training runs through Run optimisation", "sample": x[0].tolist()})
    _measure(c, [0, 1])
    return c


def _autoencoder_sample(a: float, b: float) -> Circuit:
    # A known two-dimensional latent subsystem embedded in three wires.
    c = Circuit(3, 3, name="quantum_autoencoder")
    c.add("ry", [0], params=[a]); c.add("ry", [1], params=[b])
    c.add("ry", [2], params=[0.7]); c.add("cx", [0, 2]); c.add("cx", [1, 2])
    c.add("cx", [1, 2]); c.add("cx", [0, 2])
    c.add("ry", [2], params=["theta0"]); c.add("rx", [2], params=["theta1"])
    c.parameters = {"theta0": 0.3, "theta1": -0.4}
    _measure(c, [0, 1, 2]); return c


def build_autoencoder(p: dict) -> Circuit:
    return _autoencoder_sample(0.4, 1.1)


def run_autoencoder(p: dict) -> dict:
    from scipy.optimize import minimize
    train = [_autoencoder_sample(a,b) for a,b in [(0,0),(.4,1.1),(1.2,-.6),(-.8,.9)]]
    held = [_autoencoder_sample(a,b) for a,b in [(.7,-1.3),(-.2,2.0)]]
    names = ["theta0", "theta1"]; history = []
    def populations(circuits, x):
        return [float(np.sum(np.abs(final_statevector(c,dict(zip(names,x)))[4:])**2)) for c in circuits]
    def loss(x):
        value = float(np.mean(populations(train,x)))
        history.append({"iteration":len(history),"trash_probability":value}); return value
    initial = loss([.3,-.4])
    opt = minimize(loss, [.3,-.4], method="COBYLA", options={"maxiter":p["max_iterations"]})
    c = build_autoencoder(p); c.parameters = dict(zip(names,map(float,opt.x)))
    return {"history":history,"initial_trash_probability":initial,"trash_probability":float(opt.fun),
            "held_out_trash_probability":float(np.mean(populations(held,opt.x))),
            "training_states":len(train),"test_states":len(held),"optimal_parameters":c.parameters,
            "compression":"3 input qubits → 2 latent qubits + 1 trash qubit","circuit":c.to_dict(),
            "note":"Actual ensemble training on a known compressible synthetic subspace. Fixed encoder entanglers match the preparation family; only the two trash-wire rotations are learned. No general molecular compression claim."}


def run_simulated_annealing(p: dict) -> dict:
    if p["final_temperature"] > p["initial_temperature"]:
        raise ValueError("Final temperature must not exceed initial temperature")
    rng = np.random.default_rng(p["seed"]); n = p["nodes"]; edges = _parse_weighted_edges(p["edges"], n)
    state = rng.integers(0, 2, size=n); best = state.copy();
    def value(s): return -_weighted_cut("".join(str(int(x)) for x in s[::-1]), edges)
    current = value(state); best_value = current; history = []
    for i in range(p["steps"]):
        temp = p["initial_temperature"] * (p["final_temperature"] / p["initial_temperature"]) ** (i / max(1, p["steps"] - 1))
        j = int(rng.integers(0, n)); candidate = state.copy(); candidate[j] ^= 1; nv = value(candidate)
        if nv < current or rng.random() < math.exp(-(nv - current) / max(temp, 1e-12)):
            state, current = candidate, nv
        if current < best_value: best, best_value = state.copy(), current
        history.append({"step": i + 1, "objective": -current, "best_objective": -best_value, "temperature": temp})
    bits = "".join(str(int(x)) for x in best[::-1])
    return {"best_bitstring": bits, "best_cut": -best_value, "history": history, "method": "Metropolis simulated annealing", "edges": edges, "seed": p["seed"], "steps": p["steps"], "initial_temperature": p["initial_temperature"], "final_temperature": p["final_temperature"], "schedule": "geometric",
            "note": "Classical stochastic baseline; no quantum state is used."}


def build_simulated_annealing(p: dict) -> Circuit:
    # A non-quantum baseline still gets a valid, inspectable objective preview
    # in the Algorithms tab.  It is never submitted to a quantum backend.
    c = Circuit(p["nodes"], p["nodes"], name="simulated_annealing_objective")
    c.metadata.update({"classical_baseline": True, "objective": "weighted_maxcut", "edges": p["edges"]})
    _measure(c, list(range(p["nodes"])))
    return c


def run_classical_nn(p: dict) -> dict:
    """Nonlinear MLP, trained only on the same seeded split used by QML."""
    x, y = qml_dataset(p["samples"], p["seed"], p["dataset"])
    split = int(.75 * len(x)); rng = np.random.default_rng(p["seed"])
    train, test = x[:split], x[split:]; targets = (y[:split] + 1) / 2
    width = p.get("hidden_units", 16)
    w1 = rng.normal(0, 1 / np.sqrt(2), (2, width)); b1 = np.zeros(width)
    w2 = rng.normal(0, 1 / np.sqrt(width), width); b2 = 0.0
    history = []
    def predict(z):
        h = np.tanh(z @ w1 + b1)
        score = np.clip(h @ w2 + b2, -40, 40)
        return h, 1 / (1 + np.exp(-score))
    _, initial = predict(train)
    initial_loss = float(-np.mean(targets * np.log(initial) + (1-targets) * np.log1p(-initial)))
    for epoch in range(p["epochs"]):
        h, prob = predict(train); delta = (prob - targets) / split
        dw2 = h.T @ delta; db2 = delta.sum()
        hidden_delta = delta[:, None] * w2 * (1 - h*h)
        dw1 = train.T @ hidden_delta; db1 = hidden_delta.sum(axis=0)
        rate = p["learning_rate"]
        w1 -= rate * dw1; b1 -= rate * db1; w2 -= rate * dw2; b2 -= rate * db2
        _, prob = predict(train); _, held = predict(test)
        loss = -np.mean(targets * np.log(np.clip(prob, 1e-12, 1)) + (1-targets) * np.log(np.clip(1-prob, 1e-12, 1)))
        history.append({"epoch": epoch+1, "loss": float(loss), "train_accuracy": float(np.mean(np.where(prob >= .5, 1, -1) == y[:split])), "test_accuracy": float(np.mean(np.where(held >= .5, 1, -1) == y[split:]))})
    _, held = predict(test)
    return {"history": history, "initial_loss": initial_loss, "final": history[-1],
            "weights": {"input_hidden": w1.tolist(), "hidden_output": w2.tolist()},
            "bias": {"hidden": b1.tolist(), "output": float(b2)},
            "predictions": np.where(held >= .5, 1, -1).tolist(), "test_labels": y[split:].tolist(),
            "test_probabilities": held.tolist(), "test_features": test.tolist(), "seed": p["seed"],
            "model": "2-input tanh hidden-layer MLP with sigmoid output", "hidden_units": width,
            "dataset": {"kind": p["dataset"], "train": split, "test": len(x)-split},
            "note": "Classical nonlinear baseline; held-out samples are never used in gradient updates. No quantum circuit or advantage is claimed."}


# ------------------------------------------------------------------ registry
LIBRARY: dict[str, Algorithm] = {}


def _add(a: Algorithm) -> None:
    LIBRARY[a.id] = a


_add(Algorithm(
    "bell", "Bell state", "Foundations", "Prepare and measure one of the four maximally entangled Bell states.",
    "A Hadamard puts qubit 0 into superposition and a CNOT entangles it with qubit 1. Measurement outcomes "
    "are perfectly correlated (Φ±) or anti-correlated (Ψ±); neither qubit alone has a definite value — both "
    "single-qubit Bloch vectors sit at the origin.",
    [r"|\Phi^+\rangle = \tfrac{1}{\sqrt2}(|00\rangle + |11\rangle)", r"\mathrm{CNOT}\,(H\otimes I)|00\rangle = |\Phi^+\rangle"],
    [Param("variant", "Bell state", "choice", "phi+", choices=["phi+", "phi-", "psi+", "psi-"])],
    lambda p: build_bell(_p(p, LIBRARY["bell"].params))))
_add(Algorithm(
    "ghz", "GHZ state", "Foundations", "n-qubit Greenberger–Horne–Zeilinger state.",
    "A Hadamard followed by a CNOT chain prepares (|0…0⟩ + |1…1⟩)/√2. Only the all-zeros and all-ones "
    "outcomes occur.",
    [r"|\mathrm{GHZ}_n\rangle = \tfrac{1}{\sqrt2}(|0\rangle^{\otimes n} + |1\rangle^{\otimes n})"],
    [Param("n", "Qubits", "int", 3, 2, 12)],
    lambda p: build_ghz(_p(p, LIBRARY["ghz"].params))))
_add(Algorithm(
    "teleportation", "Quantum teleportation", "Foundations",
    "Teleport an arbitrary single-qubit state using a Bell pair, two classical bits and feed-forward.",
    "Alice entangles her unknown state with half of a Bell pair, measures in the Bell basis and sends two "
    "classical bits. Bob applies X and/or Z conditioned on those bits. This demo appends the inverse "
    "preparation to Bob's qubit so success is visible as classical bit 2 always reading 0. It uses "
    "mid-circuit measurement and classical feed-forward, so it runs as per-shot trajectories.",
    [r"|\psi\rangle = R_z(\phi)R_y(\theta)|0\rangle", r"\text{Bob applies } Z^{m_0} X^{m_1}"],
    [Param("theta", "θ (RY)", "float", 1.0472, -6.3, 6.3), Param("phi", "φ (RZ)", "float", 0.5, -6.3, 6.3)],
    lambda p: build_teleport(_p(p, LIBRARY["teleportation"].params)),
    analyse=lambda r, p: analyse_teleport(r, _p(p, LIBRARY["teleportation"].params))))
_add(Algorithm(
    "superdense", "Superdense coding", "Foundations", "Send two classical bits with one qubit and shared entanglement.",
    "Alice encodes two bits by applying I, X, Z or ZX to her half of a Bell pair; Bob decodes with CNOT and H.",
    [r"(b_1 b_0) \mapsto Z^{b_0} X^{b_1}"],
    [Param("message", "Message (2 bits)", "bitstring", "10")],
    lambda p: build_superdense(_p(p, LIBRARY["superdense"].params)),
    analyse=lambda r, p: analyse_decoded(r, _p(p, LIBRARY["superdense"].params), "message")))
_add(Algorithm(
    "deutsch_jozsa", "Deutsch–Jozsa", "Oracle algorithms", "Decide whether an oracle is constant or balanced with one query.",
    "With the ancilla in |−⟩ the oracle acts as a phase kickback. After the final Hadamards the all-zero "
    "outcome has probability 1 for constant functions and 0 for balanced ones.",
    [r"P(0^n) = \left|\tfrac{1}{2^n}\sum_x (-1)^{f(x)}\right|^2"],
    [Param("n", "Input qubits", "int", 3, 1, 10),
     Param("oracle", "Oracle", "choice", "balanced", choices=["constant_zero", "constant_one", "balanced"]),
     Param("mask", "Balanced mask (n bits)", "bitstring", "101")],
    lambda p: build_dj(_p(p, LIBRARY["deutsch_jozsa"].params)),
    analyse=lambda r, p: analyse_dj(r, _p(p, LIBRARY["deutsch_jozsa"].params))))
_add(Algorithm(
    "bernstein_vazirani", "Bernstein–Vazirani", "Oracle algorithms", "Recover a hidden bitstring s from f(x) = s·x with one query.",
    "Phase kickback writes (−1)^{s·x} onto the uniform superposition; the Hadamard transform maps it to |s⟩.",
    [r"H^{\otimes n}\tfrac{1}{\sqrt{2^n}}\sum_x(-1)^{s\cdot x}|x\rangle = |s\rangle"],
    [Param("secret", "Secret string s", "bitstring", "1011")],
    lambda p: build_bv(_p(p, LIBRARY["bernstein_vazirani"].params)),
    analyse=lambda r, p: analyse_decoded(r, _p(p, LIBRARY["bernstein_vazirani"].params), "secret")))
_add(Algorithm(
    "simon", "Simon's algorithm", "Oracle algorithms", "Find the period s of a 2-to-1 function f(x) = f(x ⊕ s).",
    "Each run returns a random y with y·s = 0 (mod 2). Classical post-processing solves the linear system.",
    [r"y \cdot s \equiv 0 \pmod 2"],
    [Param("secret", "Secret s", "bitstring", "110")],
    lambda p: build_simon(_p(p, LIBRARY["simon"].params)),
    analyse=lambda r, p: analyse_simon(r, _p(p, LIBRARY["simon"].params))))
_add(Algorithm(
    "grover", "Grover's search", "Search", "Amplitude amplification for one marked item among 2^n.",
    "An oracle flips the phase of the marked state and the diffuser reflects about the mean. After "
    "⌊π/4·√N⌋ iterations the marked state dominates. Multi-controlled Z gates use a Toffoli V-chain with "
    "ancilla qubits.",
    [r"P_{\text{success}} = \sin^2\!\big((2k+1)\theta\big),\ \sin\theta = 1/\sqrt{N}"],
    [Param("marked", "Marked bitstring", "bitstring", "101"),
     Param("iterations", "Iterations (0 = optimal)", "int", 0, 0, 20)],
    lambda p: build_grover(_p(p, LIBRARY["grover"].params)),
    analyse=lambda r, p: analyse_grover(r, _p(p, LIBRARY["grover"].params))))
_add(Algorithm(
    "qft", "Quantum Fourier transform", "Fourier & phase", "Apply the QFT to a computational basis state.",
    "The QFT maps |x⟩ to a uniform-magnitude state whose phases encode x. Use the Q-sphere and statevector "
    "views to inspect phases; enable 'verify inverse' to append QFT† and measure x back.",
    [r"\mathrm{QFT}|x\rangle = \tfrac{1}{\sqrt{2^n}}\sum_k e^{2\pi i xk/2^n}|k\rangle"],
    [Param("n", "Qubits", "int", 3, 1, 8), Param("input", "Input x", "int", 5, 0, 255),
     Param("verify_inverse", "Append inverse QFT", "choice", False, choices=[False, True])],
    lambda p: build_qft(_p(p, LIBRARY["qft"].params))))
_add(Algorithm(
    "qpe", "Quantum phase estimation", "Fourier & phase", "Estimate φ for U = P(2πφ) acting on its eigenstate |1⟩.",
    "Controlled powers of U kick phases onto the counting register; an inverse QFT converts them to a binary "
    "estimate of φ with resolution 2^−t.",
    [r"U|1\rangle = e^{2\pi i\varphi}|1\rangle", r"\tilde\varphi = m / 2^t"],
    [Param("counting_qubits", "Counting qubits t", "int", 4, 1, 10), Param("phase", "True phase φ", "float", 0.3125, 0, 1)],
    lambda p: build_qpe(_p(p, LIBRARY["qpe"].params)),
    analyse=lambda r, p: analyse_qpe(r, _p(p, LIBRARY["qpe"].params))))
_add(Algorithm(
    "shor15", "Shor's algorithm (N = 15)", "Fourier & phase", "Order finding for a·x mod 15 followed by classical factor extraction.",
    "Phase estimation on the modular multiplication operator yields s/r; continued fractions recover the "
    "order r and gcd(a^{r/2} ± 1, N) gives the factors. The modular multiplier is hand-compiled for N = 15.",
    [r"U_a|y\rangle = |a y \bmod N\rangle", r"\gcd(a^{r/2}\pm1, N)"],
    [Param("a", "Base a", "choice", 7, choices=[2, 7, 8, 11, 13])],
    lambda p: build_shor15(_p(p, LIBRARY["shor15"].params)),
    analyse=lambda r, p: analyse_shor15(r, _p(p, LIBRARY["shor15"].params)),
    limitations=["Factors only N = 15 with a circuit specialised to that modulus.",
                 "Does not factor cryptographically relevant integers and says nothing about practical runtimes."]))
_add(Algorithm(
    "vqe", "Variational quantum eigensolver", "Optimisation & chemistry", "Minimise ⟨H⟩ for the two-qubit H₂ Hamiltonian.",
    "A hardware-efficient RY/CNOT ansatz is optimised with COBYLA. Energies are exact expectation values "
    "from the statevector simulator and compared with exact diagonalisation.",
    [r"E(\boldsymbol\theta) = \langle\psi(\boldsymbol\theta)|H|\psi(\boldsymbol\theta)\rangle \ge E_0"],
    [Param("layers", "Ansatz layers", "int", 2, 1, 6), Param("max_iterations", "Max iterations", "int", 150, 10, 1000),
     Param("seed", "Seed", "int", 7, 0, 2**31 - 1)],
    lambda p: build_vqe(_p(p, LIBRARY["vqe"].params)),
    variational=lambda p: run_vqe(_p(p, LIBRARY["vqe"].params))))
_add(Algorithm(
    "qaoa", "QAOA for Max-Cut", "Optimisation & chemistry", "Approximate Max-Cut on a small graph.",
    "Alternating cost (RZZ) and mixer (RX) layers are optimised to maximise the expected cut; the result is "
    "compared with the brute-force optimum.",
    [r"|\gamma,\beta\rangle = \prod_l e^{-i\beta_l B}e^{-i\gamma_l C}|+\rangle^{\otimes n}"],
    [Param("nodes", "Nodes", "int", 4, 2, 10), Param("edges", "Edges (a-b, …)", "choice", "0-1,1-2,2-3,3-0",
           choices=["0-1,1-2,2-3,3-0", "0-1,1-2,2-0", "0-1,0-2,0-3,1-2,2-3"]),
     Param("layers", "Layers p", "int", 2, 1, 5), Param("max_iterations", "Max iterations", "int", 120, 10, 1000),
     Param("shots", "Shots", "int", 2048, 1, 100000), Param("seed", "Seed", "int", 11, 0, 2**31 - 1)],
    lambda p: build_qaoa(_p(p, LIBRARY["qaoa"].params)),
    variational=lambda p: run_qaoa(_p(p, LIBRARY["qaoa"].params))))
_add(Algorithm(
    "qml_classifier", "Variational quantum classifier", "Machine learning", "Two-qubit hybrid classifier trained with parameter-shift gradients.",
    "Features are angle-encoded with RY(πx); RY/RZ layers with CNOT entanglers are trained with Adam on "
    "the mean-squared error of ⟨Z₀⟩ against ±1 labels. Gradients use the exact parameter-shift rule.",
    [r"\partial_k\langle Z\rangle = \tfrac12\big(\langle Z\rangle_{\theta_k+\pi/2} - \langle Z\rangle_{\theta_k-\pi/2}\big)"],
    [Param("dataset", "Dataset", "choice", "circle", choices=["circle", "xor", "linear"]),
     Param("samples", "Samples", "int", 60, 12, 200), Param("layers", "Layers", "int", 3, 1, 6),
     Param("epochs", "Epochs", "int", 25, 1, 200), Param("learning_rate", "Learning rate", "float", 0.1, 0.001, 1.0),
     Param("seed", "Seed", "int", 3, 0, 2**31 - 1)],
    lambda p: qml_circuit(_p(p, LIBRARY["qml_classifier"].params)["layers"]),
    variational=lambda p: run_qml(_p(p, LIBRARY["qml_classifier"].params)),
    limitations=["Two-qubit model on a synthetic 2-D dataset.", "No claim of advantage over classical classifiers."]))

_add(Algorithm(
    "weighted_qaoa", "Weighted QAOA", "Optimisation & chemistry", "QAOA for Max-Cut with non-negative edge weights.",
    "The cost Hamiltonian is the weighted Ising encoding of Max-Cut. Parameters are optimised against the exact statevector expectation and sampled afterward.",
    [r"C(z)=\sum_{(i,j)}w_{ij}(1-z_i z_j)/2"],
    [Param("nodes", "Nodes", "int", 4, 2, 8), Param("edges", "Weighted edges (a-b-w)", "text", "0-1-1.0,1-2-2.0,2-3-1.0,3-0-2.0", choices=["0-1-1.0,1-2-2.0,2-3-1.0,3-0-2.0", "0-1-1.0,1-2-1.5,2-0-2.0"]), Param("layers", "Layers p", "int", 1, 1, 3), Param("max_iterations", "Max iterations", "int", 80, 10, 500), Param("shots", "Shots", "int", 1024, 1, 100000), Param("seed", "Seed", "int", 17, 0, 2**31 - 1)],
    lambda p: build_weighted_qaoa(_p(p, LIBRARY["weighted_qaoa"].params)), variational=lambda p: run_weighted_qaoa(_p(p, LIBRARY["weighted_qaoa"].params)),
    limitations=["Small graphs only; the exact reference enumerates 2^n assignments."]))
_add(Algorithm(
    "portfolio_optimization", "Portfolio optimisation", "Optimisation & chemistry", "Solve a small mean-variance binary portfolio QUBO.",
    "Returns, per-asset risk, a cardinality budget and risk-aversion coefficient define the objective. Q-Studio enumerates the finite binary problem exactly and exposes the corresponding circuit representation.",
    [r"f(x)=-r^Tx+\lambda x^T\operatorname{diag}(\sigma)x+P(\max(0,\sum_i x_i-B))^2"],
    [Param("assets", "Assets", "int", 4, 2, 8), Param("returns", "Returns", "choice", "0.08,0.12,0.05,0.10", choices=["0.08,0.12,0.05,0.10", "0.10,0.06,0.14,0.04"]), Param("risks", "Risks", "choice", "0.20,0.35,0.15,0.25", choices=["0.20,0.35,0.15,0.25", "0.30,0.18,0.40,0.12"]), Param("budget", "Maximum holdings", "int", 2, 1, 8), Param("risk_aversion", "Risk aversion λ", "float", 0.5, 0, 10)],
    lambda p: build_portfolio(_p(p, LIBRARY["portfolio_optimization"].params)), variational=lambda p: run_portfolio(_p(p, LIBRARY["portfolio_optimization"].params)),
    limitations=["Binary selection, diagonal risk model and small exact enumeration; not financial advice."]))
_add(Algorithm(
    ESOL_ID, "ESOL water-solubility screening", "Machine learning",
    "Compare six-qubit and classical kernel predictions on measured molecular solubility.",
    "The ESOL project separates molecular families before fitting. The quantum fidelity and classical RBF kernels use the same molecular descriptors and held-out molecules.",
    [], [], build_esol, analyse=analyse_esol,
    scope="Molecular property research benchmark",
    limitations=["Quantum fidelities are computed with the ideal simulator. The circuit preview shows the encoding of one held-out molecule.",
                 "Measured water solubility is one screening property. Molecular family grouping uses generic ring scaffolds or generic acyclic graphs."],
    references=["https://deepchem.readthedocs.io/en/stable/api_reference/moleculenet.html#delaney-datasets"]))
_add(Algorithm(
    NIKKEI225_ID, "Nikkei 225 portfolio optimisation", "Optimisation & chemistry",
    "Rebalance a historical 225-asset portfolio and compare simulator samples with a full-universe classical bound.",
    "Upload OR-Library port5.txt. Start with 30 equal-weight holdings and evaluate up to three swaps using full-book covariance and transaction costs.",
    [], [], build_nikkei225, analyse=analyse_nikkei225,
    scope="Historical research benchmark",
    limitations=["The 12-qubit circuit samples a shortlist of disjoint swaps. The classical solver searches all 225 assets with a 10-second budget.",
                 "Starting holdings and trading costs are benchmark assumptions. The data contains historical summary statistics."],
    references=["https://people.brunel.ac.uk/~mastjjb/jeb/orlib/portinfo.html"]))
_add(Algorithm(
    "h2_vqe", "H₂ VQE", "Optimisation & chemistry", "Variational ground-state estimate for the documented two-qubit H₂ Hamiltonian.",
    "This is the same H₂ Hamiltonian used by the original VQE entry, exposed with an explicit chemistry name so it can be selected from the library without changing the original algorithm.",
    [r"E(\theta)=\langle\psi(\theta)|H_{H_2}|\psi(\theta)\rangle"],
    [Param("layers", "Ansatz layers", "int", 2, 1, 6), Param("max_iterations", "Max iterations", "int", 150, 10, 1000), Param("seed", "Seed", "int", 7, 0, 2**31 - 1)],
    lambda p: build_vqe(_p(p, LIBRARY["h2_vqe"].params)), variational=lambda p: run_vqe(_p(p, LIBRARY["h2_vqe"].params)),
    limitations=["Two-qubit parity-reduced H₂ model at the documented geometry; nuclear repulsion is excluded."]))
_add(Algorithm(
    "lih_vqe", "LiH VQE", "Optimisation & chemistry", "VQE for a reproducible four-qubit LiH active-space Hamiltonian.",
    "Optimises the declared four-qubit Pauli Hamiltonian against exact diagonalisation. The legacy coefficient table lacks a verified electronic-structure derivation; treat this as a finite Hamiltonian benchmark, not a qualified prediction of LiH molecular energy.",
    [r"E(\theta)=\langle\psi(\theta)|H_{LiH}|\psi(\theta)\rangle"],
    [Param("layers", "Ansatz layers", "int", 1, 1, 3), Param("max_iterations", "Max iterations", "int", 180, 10, 1000), Param("seed", "Seed", "int", 19, 0, 2**31 - 1)],
    lambda p: build_li_h_vqe(_p(p, LIBRARY["lih_vqe"].params)), variational=lambda p: run_li_h_vqe(_p(p, LIBRARY["lih_vqe"].params)),
    limitations=["Legacy coefficient provenance is unverified. Basis, active orbitals, mapping and geometry are not established by this table; do not use it as a physical LiH energy prediction."]))
_add(Algorithm(
    "quantum_kernel_classifier", "Quantum kernel classifier", "Machine learning", "Fidelity-kernel classifier using an explicit two-qubit feature map.",
    "The kernel K(x,y)=|⟨φ(x)|φ(y)⟩|² is computed from native statevectors and a regularised kernel ridge solution is evaluated on a deterministic train/test split.",
    [r"K(x,y)=|\langle\phi(x)|\phi(y)\rangle|^2"],
    [Param("dataset", "Dataset", "choice", "circle", choices=["circle", "xor", "linear"]), Param("samples", "Samples", "int", 120, 12, 1024), Param("regularization", "Regularisation", "float", 0.01, 0.0001, 2), Param("seed", "Seed", "int", 23, 0, 2**31 - 1)],
    lambda p: build_quantum_kernel(_p(p, LIBRARY["quantum_kernel_classifier"].params)), variational=lambda p: run_quantum_kernel(_p(p, LIBRARY["quantum_kernel_classifier"].params)),
    limitations=["Two-qubit feature map and small synthetic datasets; no claim of quantum advantage."]))
_add(Algorithm(
    "quantum_autoencoder", "Quantum autoencoder", "Machine learning", "Train a small circuit to minimise the trash-qubit population.",
    "A three-qubit encoder is optimised against the probability of measuring the designated trash qubit in |1⟩. The objective is evaluated directly from the statevector.",
    [r"L(\theta)=P(q_{trash}=1)"],
    [Param("max_iterations", "Max iterations", "int", 80, 10, 500)],
    lambda p: build_autoencoder(_p(p, LIBRARY["quantum_autoencoder"].params)), variational=lambda p: run_autoencoder(_p(p, LIBRARY["quantum_autoencoder"].params)),
    limitations=["Three-qubit educational benchmark; compression quality is distribution-specific."]))
_add(Algorithm(
    "simulated_annealing", "Simulated annealing baseline", "Optimisation & chemistry", "Classical Metropolis baseline for the same weighted cut objective.",
    "A seeded temperature schedule proposes single-bit flips and accepts uphill moves according to the Boltzmann rule. It is included as a transparent classical comparison to QAOA.",
    [r"P(accept)=\exp(-\Delta E/T)"],
    [Param("nodes", "Nodes", "int", 4, 2, 8), Param("edges", "Weighted edges (a-b-w)", "text", "0-1-1.0,1-2-2.0,2-3-1.0,3-0-2.0", choices=["0-1-1.0,1-2-2.0,2-3-1.0,3-0-2.0", "0-1-1.0,1-2-1.5,2-0-2.0"]), Param("steps", "Steps", "int", 3000, 1, 100000), Param("initial_temperature", "Initial temperature", "float", 2.0, 0.001, 100), Param("final_temperature", "Final temperature", "float", 0.01, 0.000001, 10), Param("seed", "Seed", "int", 29, 0, 2**31 - 1)],
    lambda p: build_simulated_annealing(_p(p, LIBRARY["simulated_annealing"].params)), variational=lambda p: run_simulated_annealing(_p(p, LIBRARY["simulated_annealing"].params)),
    limitations=["Classical stochastic baseline; no guarantee of global optimality. Accepts custom nonnegative weighted edges within the configured graph-size limit. The circuit preview is not the computation."]))
_add(Algorithm(
    "classical_neural_network", "Classical neural-network baseline", "Machine learning", "Train a nonlinear multilayer perceptron and evaluate held-out predictions.",
    "A deterministic NumPy gradient-descent baseline trains on exactly the same synthetic data split used by the variational classifier.",
    [r"p(y=1|x)=\sigma(w_2^T\tanh(W_1x+b_1)+b_2)"],
    [Param("dataset", "Dataset", "choice", "circle", choices=["circle", "xor", "linear"]), Param("samples", "Samples", "int", 512, 12, 10000), Param("hidden_units", "Hidden units", "int", 16, 2, 128), Param("epochs", "Epochs", "int", 500, 1, 3000), Param("learning_rate", "Learning rate", "float", 0.1, 0.001, 1), Param("seed", "Seed", "int", 31, 0, 2**31 - 1)],
    lambda p: Circuit(2, 0, name="classical_neural_network_baseline"), variational=lambda p: run_classical_nn(_p(p, LIBRARY["classical_neural_network"].params)),
    limitations=["Synthetic two-feature benchmark; larger input data pipelines are not implied by this classifier."]))


def catalogue() -> list[dict]:
    return [a.meta() for a in LIBRARY.values()]
