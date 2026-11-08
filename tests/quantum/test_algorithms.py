"""Every library algorithm builds, simulates and produces its documented outcome."""
import math

import pytest

from qstudio_quantum.algorithms import LIBRARY
from qstudio_quantum.simulator import RunOptions, run


def sim(aid, params=None, shots=2048):
    a = LIBRARY[aid]
    c = a.build(params or {})
    r = run(c, RunOptions(shots=shots, seed=11))
    return r, (a.analyse(r, params or {}) if a.analyse else None)


@pytest.mark.parametrize("variant,expected", [("phi+", {"00", "11"}), ("psi+", {"01", "10"})])
def test_bell(variant, expected):
    r, _ = sim("bell", {"variant": variant})
    assert set(r["counts"]) == expected


def test_ghz():
    r, _ = sim("ghz", {"n": 5})
    assert set(r["counts"]) == {"00000", "11111"}


def test_teleportation_success():
    _, a = sim("teleportation", {"theta": 0.9, "phi": 0.4}, shots=500)
    assert a["bob_returns_zero_fraction"] == 1.0


@pytest.mark.parametrize("msg", ["00", "01", "10", "11"])
def test_superdense(msg):
    _, a = sim("superdense", {"message": msg})
    assert a["match"]


def test_deutsch_jozsa():
    assert sim("deutsch_jozsa", {"n": 3, "oracle": "constant_one", "mask": "101"})[1]["verdict"] == "constant"
    assert sim("deutsch_jozsa", {"n": 3, "oracle": "balanced", "mask": "110"})[1]["verdict"] == "balanced"


def test_bernstein_vazirani():
    assert sim("bernstein_vazirani", {"secret": "10110"})[1]["match"]


def test_simon():
    assert sim("simon", {"secret": "101"})[1]["recovered"] == "101"


@pytest.mark.parametrize("marked", ["11", "101", "0110", "10011"])
def test_grover_matches_theory(marked):
    _, a = sim("grover", {"marked": marked, "iterations": 0})
    assert abs(a["success_probability"] - a["theoretical_success_probability"]) < 1e-9
    assert a["success_probability"] > 0.9


def test_qpe_exact_phase():
    assert sim("qpe", {"counting_qubits": 5, "phase": 0.40625})[1]["estimated_phase"] == 0.40625


def test_qft_inverse_round_trip():
    r, _ = sim("qft", {"n": 4, "input": 11, "verify_inverse": True})
    assert r["counts"] == {format(11, "04b"): 2048}


@pytest.mark.parametrize("a", [7, 2, 13])
def test_shor_15_factors(a):
    _, an = sim("shor15", {"a": a}, shots=1024)
    assert an["factors"] == [3, 5]


def test_vqe_reaches_ground_energy():
    v = LIBRARY["vqe"].variational({"layers": 2, "max_iterations": 200, "seed": 7})
    assert abs(v["energy"] - v["exact_ground_energy"]) < 1e-4


def test_qaoa_ring_maxcut():
    v = LIBRARY["qaoa"].variational({"layers": 2, "max_iterations": 150, "shots": 1000, "seed": 3})
    assert v["max_cut"] == 4 and v["approximation_ratio"] > 0.9


def test_qml_classifier_learns():
    v = LIBRARY["qml_classifier"].variational({"epochs": 20, "samples": 40, "seed": 3, "dataset": "linear", "layers": 2})
    assert v["history"][-1]["loss"] < v["history"][0]["loss"]
