"""Single-period OR-Library Nikkei 225 rebalancing and simulator comparison."""

from __future__ import annotations

import hashlib
import itertools
import time

import numpy as np

from .qsir import Circuit

N, HOLDINGS, MAX_SWAPS, QUBITS = 225, 30, 3, 12
RISK_AVERSION, COST_BPS, SCALE = 10.0, 10.0, 10_000.0
SWAP_TARGET_PENALTY_BP = 6.0
WEIGHT = 1 / HOLDINGS
COST = COST_BPS / 10_000
DATA_SHA256 = "96dababdb62bdf1428b487a21c0ab5a7eaa1bcf8065c0dfdaf3eff2476b8070a"


ALGORITHM_ID = "portfolio_nikkei225"
MAX_DATA_BYTES = 500_000


def load_market(text):
    if not isinstance(text, str) or not text:
        raise ValueError("Choose the OR-Library port5.txt benchmark file")
    if len(text) > MAX_DATA_BYTES:
        raise ValueError("Benchmark file must be at most 500 KB")
    raw = text.encode("ascii", errors="replace")
    if hashlib.sha256(raw).hexdigest() != DATA_SHA256:
        raise ValueError("Expected the original OR-Library port5.txt")
    rows = [line.split() for line in raw.decode("ascii").splitlines() if line.strip()]
    if int(rows[0][0]) != N:
        raise ValueError("Expected 225 assets")
    stats = np.asarray(rows[1:N + 1], dtype=float)
    corr = np.zeros((N, N))
    pairs = set()
    for a, b, value in rows[N + 1:]:
        i, j = int(a) - 1, int(b) - 1
        if not 0 <= i <= j < N or (i, j) in pairs:
            raise ValueError("Invalid or duplicate correlation row")
        pairs.add((i, j))
        corr[i, j] = corr[j, i] = float(value)
    if len(pairs) != N * (N + 1) // 2 or not np.allclose(np.diag(corr), 1):
        raise ValueError("Incomplete correlation matrix")
    covariance = corr * np.outer(stats[:, 1], stats[:, 1])
    # Roundoff in published correlations can make the covariance indefinite.
    # Clip negative eigenvalues, and record the magnitude of the repair.
    eigenvalues, vectors = np.linalg.eigh(covariance)
    repaired = (vectors * eigenvalues.clip(min=0)) @ vectors.T
    return stats[:, 0], repaired, float(np.linalg.norm(repaired - covariance))


def make_problem(mu, covariance):
    current = np.zeros(N)
    current[:HOLDINGS] = 1
    risk = SCALE * RISK_AVERSION * WEIGHT**2 * covariance
    linear = SCALE * (-WEIGHT * mu + COST * WEIGHT * (1 - current))
    return current, risk, linear


def objective(x, risk, linear):
    return float(x @ risk @ x + linear @ x)


def greedy(current, risk, linear):
    x = current.copy()
    for _ in range(MAX_SWAPS):
        held = np.flatnonzero((x == 1) & (current == 1))
        outside = np.flatnonzero((x == 0) & (current == 0))
        gradient = 2 * risk @ x + linear
        diagonal = np.diag(risk)
        changes = (gradient[outside] + diagonal[outside])[None, :] + (
            diagonal[held] - gradient[held]
        )[:, None] - 2 * risk[np.ix_(held, outside)]
        row, col = np.unravel_index(changes.argmin(), changes.shape)
        if changes[row, col] >= 0:
            break
        x[held[row]], x[outside[col]] = 0, 1
    return x


def full_universe(current, risk, linear, seconds):
    """MILP outer approximation. Valid tangents bound the convex quadratic from below."""
    from scipy.optimize import Bounds, LinearConstraint, milp
    best = greedy(current, risk, linear)
    deadline = time.monotonic() + seconds
    lower = -np.inf
    rows = [np.r_[np.ones(N), 0], np.r_[1 - current, 0]]
    rhs_lower = [HOLDINGS, -np.inf]
    rhs_upper = [HOLDINGS, MAX_SWAPS]

    def cut(x):
        gradient = 2 * risk @ x
        rows.append(np.r_[gradient, -1])
        rhs_lower.append(-np.inf)
        rhs_upper.append(float(x @ risk @ x))

    cut(current)
    cut(best)
    iterations = 0
    while time.monotonic() < deadline:
        result = milp(
            np.r_[linear, 1],
            integrality=np.r_[np.ones(N), 0],
            bounds=Bounds(np.zeros(N + 1), np.r_[np.ones(N), np.inf]),
            constraints=LinearConstraint(rows, rhs_lower, rhs_upper),
            options={"time_limit": max(0.01, deadline - time.monotonic()), "mip_rel_gap": 0.0},
        )
        iterations += 1
        dual = getattr(result, "mip_dual_bound", None)
        if dual is not None and np.isfinite(dual):
            lower = max(lower, dual)
        if result.x is None:
            break
        candidate = np.rint(result.x[:N])
        if candidate.sum() != HOLDINGS or (candidate @ (1 - current)) > MAX_SWAPS:
            raise RuntimeError("MILP returned an invalid portfolio")
        if objective(candidate, risk, linear) < objective(best, risk, linear):
            best = candidate
        gap = objective(best, risk, linear) - lower
        if gap < -1e-6:
            raise RuntimeError("Solver lower bound exceeds the feasible objective")
        if gap <= 1e-6 or result.status != 0:
            break
        cut(candidate)
    return best, (float(lower) if np.isfinite(lower) else None), iterations


def shortlist(current, risk, linear):
    held, outside = np.flatnonzero(current), np.flatnonzero(1 - current)
    gradient = 2 * risk @ current + linear
    diagonal = np.diag(risk)
    changes = (gradient[outside] + diagonal[outside])[None, :] + (
        diagonal[held] - gradient[held]
    )[:, None] - 2 * risk[np.ix_(held, outside)]
    candidates = (
        (float(changes[i, j]), int(sell), int(buy))
        for i, sell in enumerate(held) for j, buy in enumerate(outside)
    )
    chosen, used = [], set()
    for _, sell, buy in sorted(candidates):
        if sell not in used and buy not in used:
            chosen.append((sell, buy))
            used.update((sell, buy))
            if len(chosen) == QUBITS:
                return chosen
    raise RuntimeError("Could not find enough disjoint swaps")


def _swap_model(current, risk, linear, swaps):
    delta = np.zeros((N, len(swaps)))
    for column, (sell, buy) in enumerate(swaps):
        delta[sell, column], delta[buy, column] = -1, 1
    quadratic = delta.T @ risk @ delta
    a = delta.T @ (2 * risk @ current + linear) + np.diag(quadratic)
    b = 2 * np.triu(quadratic, 1)
    # Bias the sampler toward three swaps. Exact scoring still allows zero to three.
    phase_a = a + SWAP_TARGET_PENALTY_BP * (1 - 2 * MAX_SWAPS)
    phase_b = b + 2 * SWAP_TARGET_PENALTY_BP * np.triu(np.ones_like(b), 1)
    h = -phase_a / 2 - (phase_b.sum(axis=0) + phase_b.sum(axis=1)) / 4
    j = phase_b / 4
    norm = max(float(np.max(np.abs(h))), float(np.max(np.abs(j))), 1e-9)

    circuit = Circuit(len(swaps), len(swaps), name="Nikkei 225 portfolio swaps")
    for q in range(len(swaps)):
        circuit.add("h", [q])
    for gamma, beta in ((0.65, -0.42), (0.38, -0.25)):
        for q, val in enumerate(h):
            circuit.add("rz", [q], [float(f"{2 * gamma * val / norm:.12g}")])
        for q, r in itertools.combinations(range(len(swaps)), 2):
            circuit.add("rzz", [q, r], [float(f"{2 * gamma * j[q, r] / norm:.12g}")])
        for q in range(len(swaps)):
            circuit.add("rx", [q], [2 * beta])
    for q in range(len(swaps)):
        circuit.add("measure", [q], clbits=[q])
    circuit.metadata.update({
        "algorithm": ALGORITHM_ID, "data_sha256": DATA_SHA256,
        "swap_asset_ids_by_qubit": [[sell + 1, buy + 1] for sell, buy in swaps],
    })
    return circuit, delta, a, b


def _feasible_scores(current, risk, linear, delta, a, b):
    feasible = {}
    baseline = objective(current, risk, linear)
    for count in range(MAX_SWAPS + 1):
        for indices in itertools.combinations(range(delta.shape[1]), count):
            z = np.zeros(delta.shape[1])
            z[list(indices)] = 1
            mask = sum(1 << i for i in indices)
            value = objective(current + delta @ z, risk, linear)
            assert np.isclose(value, baseline + a @ z + z @ b @ z, atol=1e-8)
            feasible[format(mask, f"0{delta.shape[1]}b")] = value
    return feasible



def build_nikkei225(params):
    mu, covariance, _ = load_market(params.get("benchmark"))
    current, risk, linear = make_problem(mu, covariance)
    swaps = shortlist(current, risk, linear)
    circuit, _, _, _ = _swap_model(current, risk, linear, swaps)
    return circuit


def analyse_nikkei225(result, params):
    mu, covariance, repair = load_market(params.get("benchmark"))
    current, risk, linear = make_problem(mu, covariance)
    swaps = shortlist(current, risk, linear)
    _, delta, a, b = _swap_model(current, risk, linear, swaps)
    scores = _feasible_scores(current, risk, linear, delta, a, b)

    counts = result["counts"]
    shots = sum(counts.values())
    feasible = {bits: counts[bits] for bits in scores if counts.get(bits, 0)}
    exact_bits = min(scores, key=lambda bits: (scores[bits], bits))
    best_bits = min(feasible, key=lambda bits: (scores[bits], bits)) if feasible else None
    best_score = scores[best_bits] if best_bits is not None else None
    selected = [pair for q, pair in enumerate(swaps) if best_bits and best_bits[-1 - q] == "1"]
    initial = set(np.flatnonzero(current).tolist())
    holdings = (initial - {sell for sell, _ in selected}) | {buy for _, buy in selected}

    start = time.monotonic()
    classical, lower, iterations = full_universe(current, risk, linear, seconds=10)
    elapsed = time.monotonic() - start
    incumbent = objective(classical, risk, linear)
    # The best sampled candidate is also a valid full-universe upper bound.
    upper = min(incumbent, best_score) if best_score is not None else incumbent
    if lower is not None and upper < lower - 1e-6:
        raise RuntimeError("Classical lower bound exceeds a verified feasible objective")
    return {
        "schema": "qstudio.portfolio225/1",
        "asset_count": N, "holdings_count": HOLDINGS, "weight": WEIGHT,
        "max_swaps": MAX_SWAPS, "transaction_cost_bps": COST_BPS, "risk_aversion": RISK_AVERSION,
        "swap_target_penalty": SWAP_TARGET_PENALTY_BP,
        "data_sha256": DATA_SHA256, "covariance_repair": repair,
        "initial_objective": objective(current, risk, linear),
        "initial_holdings": [i + 1 for i in sorted(initial)],
        "best_bitstring": best_bits, "best_objective": best_score,
        "best_holdings": [i + 1 for i in sorted(holdings)] if best_bits is not None else None,
        "trades": [{"sell": sell + 1, "buy": buy + 1} for sell, buy in selected],
        "shortlist": [{"sell": sell + 1, "buy": buy + 1} for sell, buy in swaps],
        "shortlist_objective": scores[exact_bits],
        "shortlist_bitstring": exact_bits,
        "shortlist_gap": best_score - scores[exact_bits] if best_score is not None else None,
        "shots": shots, "feasible_shots": sum(feasible.values()),
        "optimal_shots": sum(count for bits, count in feasible.items()
                             if abs(scores[bits] - scores[exact_bits]) <= 1e-8),
        "classical": {
            "objective": incumbent, "lower_bound": lower,
            "absolute_gap": max(0.0, incumbent - lower) if lower is not None else None,
            "optimal": lower is not None and incumbent - lower <= 1e-6,
            "holdings": (np.flatnonzero(classical) + 1).tolist(),
            "seconds": elapsed, "iterations": iterations, "time_budget_seconds": 10,
        },
    }
