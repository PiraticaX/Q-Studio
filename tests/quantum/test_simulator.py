"""Scientific-correctness tests for the native simulator (reference vectors, tolerances)."""
import math

import numpy as np
import pytest

from qstudio_quantum.qsir import Circuit, Condition, QSIRError, circuit_metrics, validate
from qstudio_quantum.simulator import NoiseModel, RunOptions, SimulationError, final_statevector, run, unitary

TOL = 1e-9


def one_qubit(*ops):
    c = Circuit(1, 0)
    for g, p in ops:
        c.add(g, [0], params=p)
    return run(c, RunOptions(shots=0))["qubit_states"][0]["bloch"]


@pytest.mark.parametrize("ops,expected", [
    ([], [0, 0, 1]),
    ([("x", [])], [0, 0, -1]),
    ([("h", [])], [1, 0, 0]),
    ([("x", []), ("h", [])], [-1, 0, 0]),
    ([("h", []), ("s", [])], [0, 1, 0]),
    ([("h", []), ("sdg", [])], [0, -1, 0]),
    ([("ry", [math.pi / 2])], [1, 0, 0]),
    ([("rx", [math.pi / 2])], [0, -1, 0]),
    ([("ry", [math.pi / 3])], [math.sin(math.pi / 3), 0, math.cos(math.pi / 3)]),
    ([("u", [math.pi / 2, math.pi / 2, 0])], [0, 1, 0]),
])
def test_bloch_reference_states(ops, expected):
    assert np.allclose(one_qubit(*ops), expected, atol=TOL)


def test_bell_and_ghz_reference_vectors():
    c = Circuit(2, 2)
    c.add("h", [0]); c.add("cx", [0, 1])
    sv = final_statevector(c)
    assert np.allclose(sv, [1 / math.sqrt(2), 0, 0, 1 / math.sqrt(2)], atol=TOL)
    g = Circuit(3, 0)
    g.add("h", [0]); g.add("cx", [0, 1]); g.add("cx", [1, 2])
    sv = final_statevector(g)
    exp = np.zeros(8); exp[0] = exp[7] = 1 / math.sqrt(2)
    assert np.allclose(sv, exp, atol=TOL)


def test_little_endian_bit_order():
    c = Circuit(3, 3)
    c.add("x", [0])
    for q in range(3):
        c.add("measure", [q], clbits=[q])
    r = run(c, RunOptions(shots=10, seed=1))
    assert r["counts"] == {"001": 10}


def test_counts_sum_to_shots_and_probabilities_normalised():
    c = Circuit(3, 3)
    for q in range(3):
        c.add("h", [q]); c.add("measure", [q], clbits=[q])
    r = run(c, RunOptions(shots=4096, seed=3))
    assert sum(r["counts"].values()) == 4096
    assert abs(sum(r["probabilities"].values()) - 1) < 1e-12


def test_seeded_runs_are_reproducible():
    c = Circuit(2, 2)
    c.add("h", [0]); c.add("h", [1]); c.add("measure", [0], clbits=[0]); c.add("measure", [1], clbits=[1])
    a = run(c, RunOptions(shots=500, seed=42))["counts"]
    b = run(c, RunOptions(shots=500, seed=42))["counts"]
    assert a == b


def test_density_matrix_diagnostics_and_noise_reduce_purity():
    c = Circuit(2, 0)
    c.add("h", [0]); c.add("cx", [0, 1])
    r = run(c, RunOptions(shots=0, method="density_matrix", noise=NoiseModel(depolarizing_2q=0.2)))
    d = r["density_diagnostics"]
    assert abs(d["trace"] - 1) < 1e-10
    assert d["hermiticity_error"] < 1e-12
    assert d["positive_semidefinite"]
    assert d["purity"] < 0.99
    assert r["entanglement"]["global_state_pure"] is False
    assert "single_qubit_entanglement_entropy" not in r["entanglement"]  # not reported for mixed states


def test_amplitude_damping_matches_analytic_decay():
    c = Circuit(1, 1)
    c.add("x", [0]); c.add("id", [0]); c.add("measure", [0], clbits=[0])
    gamma = 0.3
    r = run(c, RunOptions(shots=0, method="density_matrix", noise=NoiseModel(amplitude_damping=gamma)))
    # damping after X and after I: P(1) = (1 - gamma)^2
    assert abs(r["probabilities"]["1"] - (1 - gamma) ** 2) < 1e-12


def test_readout_error_only_affects_counts():
    c = Circuit(1, 1)
    c.add("measure", [0], clbits=[0])
    r = run(c, RunOptions(shots=20000, seed=5, noise=NoiseModel(readout_p01=0.1)))
    assert r["probabilities"] == {"0": 1.0}
    assert abs(r["counts"].get("1", 0) / 20000 - 0.1) < 0.01


def test_bell_entanglement_metrics():
    c = Circuit(2, 0)
    c.add("h", [0]); c.add("cx", [0, 1])
    e = run(c, RunOptions(shots=0))["entanglement"]
    assert abs(e["concurrence"] - 1) < 1e-9
    assert e["ppt_entangled"]
    assert all(abs(x["entropy_bits"] - 1) < 1e-9 for x in e["single_qubit_entanglement_entropy"])
    prod = Circuit(2, 0)
    prod.add("h", [0]); prod.add("h", [1])
    e2 = run(prod, RunOptions(shots=0))["entanglement"]
    assert e2["concurrence"] < 1e-9 and not e2["ppt_entangled"]


def test_teleportation_dynamic_circuit():
    c = Circuit(3, 3)
    c.add("ry", [0], params=[1.1]); c.add("h", [1]); c.add("cx", [1, 2]); c.add("cx", [0, 1]); c.add("h", [0])
    c.add("measure", [0], clbits=[0]); c.add("measure", [1], clbits=[1])
    c.add("x", [2], condition=Condition([1], 1)); c.add("z", [2], condition=Condition([0], 1))
    c.add("ry", [2], params=[-1.1]); c.add("measure", [2], clbits=[2])
    r = run(c, RunOptions(shots=2000, seed=9))
    assert r["dynamic_circuit"] and r["state_available"] is False
    assert all(k[0] == "0" for k in r["counts"])


def test_reset_and_mid_circuit_measurement():
    c = Circuit(1, 2)
    c.add("x", [0]); c.add("measure", [0], clbits=[0]); c.add("reset", [0]); c.add("measure", [0], clbits=[1])
    assert run(c, RunOptions(shots=50, seed=1))["counts"] == {"01": 50}


def test_symbolic_parameters_require_binding():
    c = Circuit(1, 1)
    c.add("rx", [0], params=["theta/2"]); c.add("measure", [0], clbits=[0])
    with pytest.raises(QSIRError):
        run(c, RunOptions(shots=10))
    r = run(c, RunOptions(shots=0, parameter_bindings={"theta": 2 * math.pi}))
    assert abs(r["probabilities"]["1"] - 1) < 1e-9


@pytest.mark.parametrize("bad", [
    lambda c: c.add("cx", [0, 0]),
    lambda c: c.add("h", [5]),
    lambda c: c.add("rx", [0]),
    lambda c: c.add("measure", [0], clbits=[9]),
    lambda c: c.add("nonsense", [0]),
    lambda c: c.add("x", [0], condition=Condition([7], 1)),
])
def test_invalid_operations_rejected(bad):
    c = Circuit(2, 1)
    bad(c)
    with pytest.raises(QSIRError):
        validate(c)


def test_qubit_limits_enforced():
    with pytest.raises(SimulationError):
        run(Circuit(13, 0), RunOptions(method="density_matrix", shots=0))


def test_gate_identities_via_unitary():
    def u(ops, n=2):
        c = Circuit(n, 0)
        for g, q, p in ops:
            c.add(g, q, params=p)
        return unitary(c)
    from qstudio_quantum.simulator import equivalent_up_to_global_phase as eq
    assert eq(u([("h", [1], []), ("cx", [0, 1], []), ("h", [1], [])]), u([("cz", [0, 1], [])]))
    assert eq(u([("cx", [0, 1], []), ("cx", [1, 0], []), ("cx", [0, 1], [])]), u([("swap", [0, 1], [])]))
    assert eq(u([("s", [0], []), ("s", [0], [])], 1), u([("z", [0], [])], 1))
    assert eq(u([("sx", [0], []), ("sx", [0], [])], 1), u([("x", [0], [])], 1))
    assert eq(u([("rzz", [0, 1], [0.7])]), u([("cx", [0, 1], []), ("rz", [1], [0.7]), ("cx", [0, 1], [])]))


def test_metrics_and_hash_stability():
    a = Circuit(2, 0); a.add("h", [0]); a.add("cx", [0, 1]); a.add("t", [1])
    b = Circuit.from_dict(a.to_dict())
    assert a.content_hash() == b.content_hash()
    m = circuit_metrics(a)
    assert m["depth"] == 3 and m["two_qubit_gates"] == 1 and m["t_count"] == 1
