"""Q-Studio native simulator (statevector + density matrix, with noise).

All results are computed numerically from the circuit — nothing is fabricated.
State information (statevector, density matrix, Bloch vectors, Q-sphere) is
only returned when the simulation method genuinely produced it.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from .gates import GATES, X
from .qsir import Circuit, QSIRError, circuit_metrics, eval_param, is_dynamic, validate

ENGINE_NAME = "qstudio-native"
ENGINE_VERSION = "1.0.0"
MAX_STATEVECTOR_QUBITS = 24
MAX_DENSITY_QUBITS = 12
MAX_DYNAMIC_QUBITS = 16
MAX_SHOTS = 1_000_000
MAX_DYNAMIC_SHOT_OPS = 5_000_000  # shots * operations budget for trajectory mode
STATE_PAYLOAD_QUBITS = 12          # statevector returned to clients up to this size
DENSITY_PAYLOAD_QUBITS = 6


class SimulationError(RuntimeError):
    pass


@dataclass
class NoiseModel:
    """Synthetic noise model. Probabilities are per gate application, per qubit."""

    depolarizing_1q: float = 0.0
    depolarizing_2q: float = 0.0
    bit_flip: float = 0.0
    phase_flip: float = 0.0
    amplitude_damping: float = 0.0
    phase_damping: float = 0.0
    readout_p01: float = 0.0  # P(read 1 | prepared 0)
    readout_p10: float = 0.0  # P(read 0 | prepared 1)
    source: str = "synthetic"

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> "NoiseModel | None":
        if not d:
            return None
        allowed = {k for k in cls.__dataclass_fields__}
        kw = {k: v for k, v in d.items() if k in allowed}
        nm = cls(**kw)
        for k, v in asdict(nm).items():
            if k == "source":
                continue
            if not (0.0 <= float(v) <= 1.0):
                raise SimulationError(f"Noise parameter '{k}' must be within [0, 1]")
        return nm if nm.active() else None

    def active(self) -> bool:
        return any(float(v) > 0 for k, v in asdict(self).items() if k != "source")

    def gate_noise(self) -> bool:
        return any(getattr(self, k) > 0 for k in ("depolarizing_1q", "depolarizing_2q", "bit_flip",
                                                   "phase_flip", "amplitude_damping", "phase_damping"))


@dataclass
class RunOptions:
    shots: int = 1024
    seed: int | None = None
    method: str = "auto"  # auto | statevector | density_matrix
    noise: NoiseModel | None = None
    parameter_bindings: dict[str, float] = field(default_factory=dict)
    include_state: bool = True


# ----------------------------------------------------------------- kernels
def _apply_sv(state: np.ndarray, u: np.ndarray, qubits: list[int], n: int) -> np.ndarray:
    k = len(qubits)
    axes = [n - 1 - q for q in qubits]
    ut = u.reshape((2,) * (2 * k))
    out = np.tensordot(ut, state, axes=(list(range(k, 2 * k)), axes))
    return np.moveaxis(out, list(range(k)), axes)


def _apply_dm(rho: np.ndarray, u: np.ndarray, qubits: list[int], n: int) -> np.ndarray:
    k = len(qubits)
    ut = u.reshape((2,) * (2 * k))
    row_axes = [n - 1 - q for q in qubits]
    out = np.tensordot(ut, rho, axes=(list(range(k, 2 * k)), row_axes))
    out = np.moveaxis(out, list(range(k)), row_axes)
    col_axes = [2 * n - 1 - q for q in qubits]
    out = np.tensordot(ut.conj(), out, axes=(list(range(k, 2 * k)), col_axes))
    return np.moveaxis(out, list(range(k)), col_axes)


def _apply_kraus(rho: np.ndarray, kraus: list[np.ndarray], qubits: list[int], n: int) -> np.ndarray:
    acc = np.zeros_like(rho)
    for k in kraus:
        acc = acc + _apply_dm(rho, k, qubits, n)
    return acc


_PAULIS = [np.eye(2, dtype=complex), X, np.array([[0, -1j], [1j, 0]]), np.array([[1, 0], [0, -1]], dtype=complex)]


def _depol_kraus(p: float, nq: int) -> list[np.ndarray]:
    if nq == 1:
        ops = _PAULIS
    else:
        ops = [np.kron(a, b) for a in _PAULIS for b in _PAULIS]
    m = len(ops)
    out = [np.sqrt(1 - p) * ops[0]]
    out += [np.sqrt(p / (m - 1)) * o for o in ops[1:]]
    return out


def _single_qubit_channels(nm: NoiseModel) -> list[list[np.ndarray]]:
    chans: list[list[np.ndarray]] = []
    if nm.bit_flip > 0:
        p = nm.bit_flip
        chans.append([np.sqrt(1 - p) * _PAULIS[0], np.sqrt(p) * _PAULIS[1]])
    if nm.phase_flip > 0:
        p = nm.phase_flip
        chans.append([np.sqrt(1 - p) * _PAULIS[0], np.sqrt(p) * _PAULIS[3]])
    if nm.amplitude_damping > 0:
        g = nm.amplitude_damping
        chans.append([np.array([[1, 0], [0, np.sqrt(1 - g)]], dtype=complex),
                      np.array([[0, np.sqrt(g)], [0, 0]], dtype=complex)])
    if nm.phase_damping > 0:
        lam = nm.phase_damping
        chans.append([np.array([[1, 0], [0, np.sqrt(1 - lam)]], dtype=complex),
                      np.array([[0, 0], [0, np.sqrt(lam)]], dtype=complex)])
    return chans


# ------------------------------------------------------------------ engine
class _Backend:
    """Holds either a statevector or a density matrix and applies operations."""

    def __init__(self, n: int, density: bool, noise: NoiseModel | None):
        self.n = n
        self.density = density
        self.noise = noise
        if density:
            self.state = np.zeros((2,) * (2 * n), dtype=complex)
            self.state[(0,) * (2 * n)] = 1.0
        else:
            self.state = np.zeros((2,) * n, dtype=complex)
            self.state[(0,) * n] = 1.0
        self._sq_channels = _single_qubit_channels(noise) if noise else []

    def apply(self, u: np.ndarray, qubits: list[int]) -> None:
        if self.density:
            self.state = _apply_dm(self.state, u, qubits, self.n)
            self._gate_noise(qubits)
        else:
            self.state = _apply_sv(self.state, u, qubits, self.n)

    def _gate_noise(self, qubits: list[int]) -> None:
        nm = self.noise
        if nm is None:
            return
        if len(qubits) == 1 and nm.depolarizing_1q > 0:
            self.state = _apply_kraus(self.state, _depol_kraus(nm.depolarizing_1q, 1), qubits, self.n)
        if len(qubits) >= 2 and nm.depolarizing_2q > 0:
            # Two-qubit depolarising on each adjacent pair of the operands.
            for i in range(len(qubits) - 1):
                pair = qubits[i:i + 2]
                self.state = _apply_kraus(self.state, _depol_kraus(nm.depolarizing_2q, 2), pair, self.n)
        for ch in self._sq_channels:
            for q in qubits:
                self.state = _apply_kraus(self.state, ch, [q], self.n)

    def prob_one(self, q: int) -> float:
        if self.density:
            n = self.n
            d = 2**n
            diag = np.real(np.diagonal(self.state.reshape(d, d))).reshape((2,) * n)
            return float(np.clip(np.take(diag, 1, axis=n - 1 - q).sum(), 0.0, 1.0))
        amp = np.take(self.state, 1, axis=self.n - 1 - q)
        return float(np.clip(np.vdot(amp, amp).real, 0.0, 1.0))

    def collapse(self, q: int, outcome: int, p: float) -> None:
        proj = np.zeros((2, 2), dtype=complex)
        proj[outcome, outcome] = 1.0
        if self.density:
            self.state = _apply_dm(self.state, proj, [q], self.n) / max(p, 1e-300)
        else:
            self.state = _apply_sv(self.state, proj, [q], self.n) / np.sqrt(max(p, 1e-300))

    def probabilities(self) -> np.ndarray:
        if self.density:
            d = 2**self.n
            p = np.real(np.diagonal(self.state.reshape(d, d))).copy()
        else:
            p = np.abs(self.state.reshape(-1)) ** 2
        p = np.clip(p, 0.0, None)
        s = p.sum()
        return p / s if s > 0 else p


def _resolve_unitary(op, bindings: dict[str, float]) -> np.ndarray:
    spec = GATES[op.gate]
    params = [eval_param(p, bindings) for p in op.params]
    return spec.unitary(params)


def _bits_to_string(bits: np.ndarray) -> str:
    # bits[b] is classical bit b; little-endian => bit 0 rightmost.
    return "".join("1" if bits[b] else "0" for b in range(len(bits) - 1, -1, -1))


def _choose_method(c: Circuit, opts: RunOptions) -> str:
    m = opts.method
    if m == "auto":
        m = "density_matrix" if (opts.noise and opts.noise.gate_noise()) else "statevector"
    if m not in ("statevector", "density_matrix"):
        raise SimulationError(f"Unknown simulation method '{m}'")
    if m == "statevector" and opts.noise and opts.noise.gate_noise():
        raise SimulationError("Gate noise requires the density_matrix method")
    limit = MAX_DENSITY_QUBITS if m == "density_matrix" else MAX_STATEVECTOR_QUBITS
    if c.num_qubits > limit:
        raise SimulationError(f"{m} simulation is limited to {limit} qubits in this deployment "
                              f"(circuit has {c.num_qubits}); memory grows exponentially")
    return m


def run(c: Circuit, opts: RunOptions | None = None) -> dict[str, Any]:
    """Simulate ``c`` and return a JSON-serialisable result document."""
    opts = opts or RunOptions()
    t0 = time.perf_counter()
    bindings = {**c.parameters, **(opts.parameter_bindings or {})}
    work = c.copy()
    work.parameters = bindings
    warnings = validate(work, require_bound=True)
    if opts.shots < 0 or opts.shots > MAX_SHOTS:
        raise SimulationError(f"shots must be between 0 and {MAX_SHOTS}")
    method = _choose_method(work, opts)
    density = method == "density_matrix"
    seed = opts.seed if opts.seed is not None else int(np.random.SeedSequence().entropy % (2**31))
    rng = np.random.default_rng(seed)
    n = work.num_qubits
    dynamic = is_dynamic(work)
    measured_any = any(o.gate == "measure" for o in work.operations)

    result: dict[str, Any] = {
        "engine": ENGINE_NAME,
        "engine_version": ENGINE_VERSION,
        "method": method,
        "num_qubits": n,
        "num_clbits": work.num_clbits,
        "shots": opts.shots,
        "seed": seed,
        "bit_order": "little (classical bit 0 is the right-most character)",
        "dynamic_circuit": dynamic,
        "noise": asdict(opts.noise) if opts.noise else None,
        "warnings": warnings,
        "metrics": circuit_metrics(work),
        "parameter_bindings": bindings,
    }

    if dynamic:
        if n > MAX_DYNAMIC_QUBITS:
            raise SimulationError(f"Dynamic circuits are limited to {MAX_DYNAMIC_QUBITS} qubits")
        if opts.shots < 1:
            raise SimulationError("Dynamic circuits (mid-circuit measurement/reset/feed-forward) require shots >= 1")
        if opts.shots * max(len(work.operations), 1) > MAX_DYNAMIC_SHOT_OPS:
            raise SimulationError("shots × operations exceeds the trajectory budget for dynamic circuits")
        counts: dict[str, int] = {}
        for _ in range(opts.shots):
            be = _Backend(n, density, opts.noise)
            cl = np.zeros(max(work.num_clbits, 0), dtype=np.int8)
            for op in work.operations:
                if op.condition is not None:
                    val = sum(int(cl[b]) << i for i, b in enumerate(op.condition.clbits))
                    if val != op.condition.value:
                        continue
                if op.gate == "barrier":
                    continue
                if op.gate in ("measure", "reset"):
                    q = op.qubits[0]
                    p1 = be.prob_one(q)
                    outcome = int(rng.random() < p1)
                    be.collapse(q, outcome, p1 if outcome else 1 - p1)
                    if op.gate == "measure":
                        rec = outcome
                        if opts.noise:
                            flip = opts.noise.readout_p10 if outcome else opts.noise.readout_p01
                            if flip > 0 and rng.random() < flip:
                                rec ^= 1
                        cl[op.clbits[0]] = rec
                    elif outcome == 1:
                        be.apply(X, [q])
                    continue
                be.apply(_resolve_unitary(op, bindings), op.qubits)
            key = _bits_to_string(cl)
            counts[key] = counts.get(key, 0) + 1
        result["counts"] = dict(sorted(counts.items()))
        result["probabilities"] = None
        result["probabilities_note"] = ("Exact outcome probabilities are not computed for dynamic circuits; "
                                        "counts are sampled per-shot trajectories.")
        result["state_available"] = False
        result["state_note"] = ("No single final quantum state exists for a circuit with mid-circuit "
                                "measurement or feed-forward; state views are disabled.")
        result["runtime_ms"] = round((time.perf_counter() - t0) * 1000, 3)
        return result

    # Static circuit: evolve once, then sample terminal measurements.
    be = _Backend(n, density, opts.noise)
    meas_map: dict[int, int] = {}
    for op in work.operations:
        if op.gate == "barrier":
            continue
        if op.gate == "measure":
            meas_map[op.clbits[0]] = op.qubits[0]
            continue
        be.apply(_resolve_unitary(op, bindings), op.qubits)

    probs = be.probabilities()
    result["basis_probabilities"] = _top_probabilities(probs, n) if n <= 20 else None

    if measured_any:
        nc = work.num_clbits
        idx = np.arange(2**n)
        values = np.zeros(2**n, dtype=np.int64)
        for b, q in meas_map.items():
            values |= ((idx >> q) & 1) << b
        dist = np.bincount(values, weights=probs, minlength=2**nc) if nc <= 24 else None
        if dist is not None:
            nz = np.nonzero(dist > 1e-15)[0]
            result["probabilities"] = {format(int(v), f"0{nc}b"): float(dist[v]) for v in nz}
        if opts.shots > 0:
            samples = rng.choice(2**n, size=opts.shots, p=probs)
            bits = ((values[samples][:, None] >> np.arange(nc)) & 1).astype(np.int8)
            if opts.noise and (opts.noise.readout_p01 > 0 or opts.noise.readout_p10 > 0):
                r = rng.random(bits.shape)
                flip = np.where(bits == 1, r < opts.noise.readout_p10, r < opts.noise.readout_p01)
                measured_cols = np.zeros(nc, dtype=bool)
                measured_cols[list(meas_map)] = True
                bits = np.where(flip & measured_cols[None, :], 1 - bits, bits)
                result["readout_error_applied_to"] = "counts"
            weights = (bits.astype(np.int64) << np.arange(nc)).sum(axis=1)
            uniq, cnt = np.unique(weights, return_counts=True)
            result["counts"] = {format(int(u), f"0{nc}b"): int(k) for u, k in zip(uniq, cnt)}
        else:
            result["counts"] = None
    else:
        result["counts"] = None
        result["probabilities"] = None
        if opts.shots > 0:
            result["warnings"].append({"op_id": None, "message": "Circuit has no measurements; no counts were sampled."})

    result["state_available"] = True
    result["state_note"] = ("Simulator state before terminal measurements. Simulator-only: hardware "
                            "executions expose measurement statistics, not the quantum state.")
    if opts.include_state:
        result.update(state_views(be.state, n, density))
    result["runtime_ms"] = round((time.perf_counter() - t0) * 1000, 3)
    return result


def _top_probabilities(probs: np.ndarray, n: int, limit: int = 256) -> dict[str, float]:
    order = np.argsort(-probs)[:limit]
    return {format(int(i), f"0{n}b"): float(probs[i]) for i in order if probs[i] > 1e-12}


# -------------------------------------------------------------- state views
def _cplx(v: complex) -> list[float]:
    return [float(np.real(v)), float(np.imag(v))]


def reduced_density_matrix(state: np.ndarray, n: int, keep: list[int], density: bool) -> np.ndarray:
    """Partial trace keeping qubits ``keep`` (matrix ordered with keep[0] most significant)."""
    k = len(keep)
    if density:
        rho = state
        trace_out = [q for q in range(n) if q not in keep]
        # trace qubits one by one (highest axis first to keep indices valid)
        cur_n = n
        cur = rho
        remaining = list(range(n))
        for q in sorted(trace_out, reverse=True):
            pos = remaining.index(q)
            ax_r = cur_n - 1 - pos
            ax_c = 2 * cur_n - 1 - pos
            cur = np.trace(cur, axis1=ax_r, axis2=ax_c)
            remaining.pop(pos)
            cur_n -= 1
        # cur axes: rows for remaining (axis i = qubit remaining[cur_n-1-i]), then cols
        order_rows = [cur_n - 1 - remaining.index(q) for q in keep]
        order_cols = [cur_n + a for a in order_rows]
        cur = np.transpose(cur, order_rows + order_cols)
        return cur.reshape(2**k, 2**k)
    axes = [n - 1 - q for q in keep]
    psi = np.moveaxis(state, axes, list(range(k))).reshape(2**k, -1)
    return psi @ psi.conj().T


def bloch_vector(rho1: np.ndarray) -> list[float]:
    x = 2 * np.real(rho1[0, 1])
    y = -2 * np.imag(rho1[0, 1])
    z = np.real(rho1[0, 0] - rho1[1, 1])
    return [float(x), float(y), float(z)]


def von_neumann_entropy(rho: np.ndarray) -> float:
    ev = np.linalg.eigvalsh((rho + rho.conj().T) / 2)
    ev = ev[ev > 1e-12]
    return float(-(ev * np.log2(ev)).sum())


def concurrence(rho: np.ndarray) -> float:
    """Wootters concurrence for a two-qubit density matrix."""
    yy = np.kron(_PAULIS[2], _PAULIS[2])
    r = rho @ yy @ rho.conj() @ yy
    ev = np.sqrt(np.clip(np.sort(np.real(np.linalg.eigvals(r)))[::-1], 0, None))
    return float(max(0.0, ev[0] - ev[1] - ev[2] - ev[3]))


def negativity(rho: np.ndarray) -> tuple[float, float]:
    """Return (negativity, min eigenvalue of partial transpose) for two qubits."""
    pt = rho.reshape(2, 2, 2, 2).transpose(0, 3, 2, 1).reshape(4, 4)
    ev = np.linalg.eigvalsh((pt + pt.conj().T) / 2)
    return float(np.abs(ev[ev < 0]).sum()), float(ev.min())


def state_views(state: np.ndarray, n: int, density: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if density:
        d = 2**n
        rho = state.reshape(d, d)
        purity = float(np.real(np.trace(rho @ rho)))
        ev = np.linalg.eigvalsh((rho + rho.conj().T) / 2)
        out["density_diagnostics"] = {
            "trace": float(np.real(np.trace(rho))),
            "hermiticity_error": float(np.abs(rho - rho.conj().T).max()),
            "min_eigenvalue": float(ev.min()),
            "positive_semidefinite": bool(ev.min() > -1e-9),
            "purity": purity,
            "eigenvalues": [float(v) for v in ev[::-1][:16]],
        }
        if n <= DENSITY_PAYLOAD_QUBITS:
            out["density_matrix"] = [[_cplx(v) for v in row] for row in rho]
        else:
            out["density_matrix"] = None
            out["density_matrix_note"] = f"Density matrix not transmitted above {DENSITY_PAYLOAD_QUBITS} qubits"
        out["statevector"] = None
        out["statevector_note"] = "Mixed-state simulation: no statevector exists."
        global_pure = purity > 1 - 1e-9
    else:
        vec = state.reshape(-1)
        out["norm"] = float(np.vdot(vec, vec).real)
        if n <= STATE_PAYLOAD_QUBITS:
            out["statevector"] = [_cplx(v) for v in vec]
        else:
            out["statevector"] = None
            out["statevector_note"] = f"Statevector not transmitted above {STATE_PAYLOAD_QUBITS} qubits"
        if n <= DENSITY_PAYLOAD_QUBITS:
            rho = np.outer(vec, vec.conj())
            out["density_matrix"] = [[_cplx(v) for v in row] for row in rho]
            out["density_diagnostics"] = {"trace": float(np.real(np.trace(rho))), "purity": 1.0,
                                          "hermiticity_error": 0.0, "min_eigenvalue": 0.0,
                                          "positive_semidefinite": True, "eigenvalues": [1.0]}
        if n <= 10:
            out["qsphere"] = qsphere(vec, n)
        global_pure = True

    qubits = []
    if n <= 20:
        for q in range(n):
            r1 = reduced_density_matrix(state, n, [q], density)
            purity = float(np.real(np.trace(r1 @ r1)))
            qubits.append({"qubit": q, "bloch": bloch_vector(r1), "purity": purity,
                           "reduced_density_matrix": [[_cplx(v) for v in row] for row in r1]})
    out["qubit_states"] = qubits
    out["qubit_states_note"] = ("Single-qubit Bloch vectors are reduced states; they do not capture "
                                "correlations or entanglement between qubits.")

    ent: dict[str, Any] = {"global_state_pure": global_pure}
    if n >= 2 and n <= 12:
        if global_pure:
            ent["single_qubit_entanglement_entropy"] = [
                {"partition": f"q{q} | rest", "entropy_bits": von_neumann_entropy(
                    np.array([[complex(*v) for v in row] for row in qubits[q]["reduced_density_matrix"]]))}
                for q in range(n)
            ]
            ent["entropy_note"] = "Entanglement entropy is valid because the global state is pure."
        else:
            ent["entropy_note"] = ("Global state is mixed: reduced-state entropy is not an entanglement "
                                   "measure and is not reported as one.")
        if n == 2:
            rho2 = reduced_density_matrix(state, n, [1, 0], density)
            neg, mineig = negativity(rho2)
            ent["concurrence"] = concurrence(rho2)
            ent["negativity"] = neg
            ent["ppt_min_eigenvalue"] = mineig
            ent["ppt_entangled"] = bool(mineig < -1e-9)
        if n <= 8:
            mi = []
            for a in range(n):
                for b in range(a + 1, n):
                    ra = reduced_density_matrix(state, n, [a], density)
                    rb = reduced_density_matrix(state, n, [b], density)
                    rab = reduced_density_matrix(state, n, [b, a], density)
                    mi.append({"pair": [a, b], "mutual_information_bits": max(0.0,
                               von_neumann_entropy(ra) + von_neumann_entropy(rb) - von_neumann_entropy(rab))})
            ent["mutual_information"] = mi
    out["entanglement"] = ent
    return out


def qsphere(vec: np.ndarray, n: int, threshold: float = 1e-6) -> dict[str, Any]:
    """Q-sphere layout: latitude by Hamming weight, phase relative to the largest amplitude."""
    mags = np.abs(vec)
    ref = int(np.argmax(mags))
    gphase = np.angle(vec[ref])
    by_weight: dict[int, list[int]] = {}
    for i in range(2**n):
        by_weight.setdefault(bin(i).count("1"), []).append(i)
    points = []
    hidden = 0
    for w, idxs in by_weight.items():
        theta = np.pi * w / n
        for k, i in enumerate(idxs):
            if mags[i] < threshold:
                hidden += 1
                continue
            phi = 2 * np.pi * k / len(idxs)
            ph = float(np.angle(vec[i] * np.exp(-1j * gphase)))
            points.append({
                "basis": format(i, f"0{n}b"), "index": i, "weight": w,
                "theta": float(theta), "phi": float(phi),
                "xyz": [float(np.sin(theta) * np.cos(phi)), float(np.sin(theta) * np.sin(phi)), float(np.cos(theta))],
                "amplitude": _cplx(vec[i]), "magnitude": float(mags[i]),
                "probability": float(mags[i] ** 2), "phase": ph,
            })
    return {"points": points, "threshold": threshold, "hidden_states": hidden,
            "phase_reference": format(ref, f"0{n}b"),
            "note": "Phases are shown relative to the largest-amplitude basis state (global phase removed)."}


def unitary(c: Circuit, bindings: dict[str, float] | None = None) -> np.ndarray:
    """Full unitary of a measurement-free circuit (used by equivalence tests)."""
    n = c.num_qubits
    if n > 10:
        raise SimulationError("Unitary construction limited to 10 qubits")
    b = {**c.parameters, **(bindings or {})}
    cols = []
    for i in range(2**n):
        st = np.zeros(2**n, dtype=complex)
        st[i] = 1
        st = st.reshape((2,) * n)
        for op in c.operations:
            if op.gate in ("barrier", "measure"):
                continue
            if op.gate == "reset" or op.condition is not None:
                raise QSIRError("Unitary undefined for reset / classically controlled operations")
            st = _apply_sv(st, _resolve_unitary(op, b), op.qubits, n)
        cols.append(st.reshape(-1))
    return np.array(cols).T


def equivalent_up_to_global_phase(u1: np.ndarray, u2: np.ndarray, tol: float = 1e-8) -> bool:
    if u1.shape != u2.shape:
        return False
    idx = np.unravel_index(np.argmax(np.abs(u1)), u1.shape)
    if abs(u2[idx]) < tol:
        return False
    phase = u1[idx] / u2[idx]
    return bool(np.allclose(u1, u2 * phase, atol=tol))


def expectation_pauli_sum(vec: np.ndarray, n: int, terms: list[tuple[float, str]]) -> float:
    """<psi| sum_k c_k P_k |psi>; Pauli strings are written with qubit n-1 left-most."""
    psi = vec.reshape((2,) * n)
    total = 0.0
    pm = {"I": _PAULIS[0], "X": _PAULIS[1], "Y": _PAULIS[2], "Z": _PAULIS[3]}
    for coeff, label in terms:
        if len(label) != n:
            raise SimulationError(f"Pauli string '{label}' has wrong length for {n} qubits")
        phi = psi
        for pos, ch in enumerate(label):
            if ch != "I":
                phi = _apply_sv(phi, pm[ch], [n - 1 - pos], n)
        total += coeff * float(np.real(np.vdot(psi.reshape(-1), phi.reshape(-1))))
    return total


def final_statevector(c: Circuit, bindings: dict[str, float] | None = None) -> np.ndarray:
    b = {**c.parameters, **(bindings or {})}
    n = c.num_qubits
    st = np.zeros((2,) * n, dtype=complex)
    st[(0,) * n] = 1
    for op in c.operations:
        if op.gate in ("barrier", "measure"):
            continue
        if op.gate == "reset" or op.condition is not None:
            raise SimulationError("final_statevector undefined for dynamic circuits")
        st = _apply_sv(st, _resolve_unitary(op, b), op.qubits, n)
    return st.reshape(-1)
