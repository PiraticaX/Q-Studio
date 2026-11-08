"""QSIR conversion tests: parsers (code → circuit) and generators (circuit → code), round trips."""
import json
import math
import os

import pytest

from qstudio_quantum.generators import generate
from qstudio_quantum.parsers import parse_source
from qstudio_quantum.qsir import Circuit, Condition
from qstudio_quantum.simulator import RunOptions, equivalent_up_to_global_phase, run, unitary

ALL_GATES_CIRCUIT = None


def all_gates() -> Circuit:
    c = Circuit(3, 0, name="all")
    for g in ["id", "x", "y", "z", "h", "s", "sdg", "t", "tdg", "sx", "sxdg"]:
        c.add(g, [0])
    c.add("p", [1], params=[0.3]); c.add("rx", [2], params=["pi/3"]); c.add("ry", [0], params=[0.7]); c.add("rz", [1], params=[-1.1])
    c.add("u", [2], params=[0.1, 0.2, 0.3])
    for g in ["cx", "cy", "cz", "ch", "swap", "iswap"]:
        c.add(g, [0, 2])
    for g in ["crx", "cry", "crz", "cp", "rxx", "ryy", "rzz"]:
        c.add(g, [1, 0], params=[0.37])
    c.add("ccx", [0, 1, 2]); c.add("cswap", [2, 0, 1])
    return c


@pytest.mark.parametrize("target,fw", [("qiskit", "qiskit"), ("cirq", "cirq"), ("pennylane", "pennylane"),
                                       ("openqasm2", "openqasm"), ("openqasm3", "openqasm")])
def test_round_trip_unitary_equivalence(target, fw):
    c = all_gates()
    g = generate(c, target)
    res = parse_source(g.code, fw)
    assert res.circuit is not None, res.to_dict()
    assert not res.unsupported, res.unsupported
    assert equivalent_up_to_global_phase(unitary(c), unitary(res.circuit))


def test_qsir_json_round_trip():
    c = all_gates()
    assert Circuit.from_dict(json.loads(generate(c, "qsir").code)).content_hash() == c.content_hash()


def dynamic_teleport() -> Circuit:
    c = Circuit(3, 3, name="tp")
    c.add("h", [1]); c.add("cx", [1, 2]); c.add("cx", [0, 1]); c.add("h", [0])
    c.add("measure", [0], clbits=[0]); c.add("measure", [1], clbits=[1])
    c.add("x", [2], condition=Condition([1], 1)); c.add("z", [2], condition=Condition([0], 1)); c.add("measure", [2], clbits=[2])
    return c


@pytest.mark.parametrize("target,fw", [("qiskit", "qiskit"), ("openqasm2", "openqasm"), ("openqasm3", "openqasm")])
def test_round_trip_classical_conditions(target, fw):
    c = dynamic_teleport()
    res = parse_source(generate(c, target).code, fw)
    assert res.fidelity == "exact", res.to_dict()
    a = run(c, RunOptions(shots=500, seed=4))["counts"]
    b = run(res.circuit, RunOptions(shots=500, seed=4))["counts"]
    assert a == b


QISKIT_SRC = '''
from qiskit import QuantumCircuit, QuantumRegister, ClassicalRegister
from qiskit.circuit import Parameter
import numpy as np
n = 3
theta = Parameter("θ")
qr = QuantumRegister(n, "q")
cr = ClassicalRegister(n, "c")
qc = QuantumCircuit(qr, cr)
qc.h(qr[0])
for i in range(n - 1):
    qc.cx(i, i + 1)
qc.rz(theta / 2, 2)
qc.barrier()
qc.measure(qr, cr)
with qc.if_test((cr[0], 1)):
    qc.x(1)
qc.x(0).c_if(cr, 3)
print(qc)
'''


def test_qiskit_static_parsing_loops_registers_parameters_conditions():
    res = parse_source(QISKIT_SRC)
    assert res.framework == "qiskit" and res.fidelity == "exact", res.to_dict()
    c = res.circuit
    gates = [o.gate for o in c.operations]
    assert gates[:3] == ["h", "cx", "cx"]
    assert c.operations[3].params == ["theta/2.0"] or "theta" in str(c.operations[3].params[0])
    conds = [o for o in c.operations if o.condition]
    assert conds[0].condition.clbits == [0] and conds[1].condition.clbits == [0, 1, 2] and conds[1].condition.value == 3
    assert c.operations[3].source_line == 13


def test_unsupported_constructs_reported_with_lines_and_source_untouched(tmp_path):
    marker = tmp_path / "executed.txt"
    src = f'''
from qiskit import QuantumCircuit
import os
qc = QuantumCircuit(2)
qc.h(0)
qc.append(MyCustomGate(), [0, 1])
os.system("touch {marker}")
for q in get_qubits():
    qc.x(q)
qc.measure_all()
'''
    res = parse_source(src)
    assert res.fidelity == "partial"
    lines = sorted(u["line"] for u in res.unsupported)
    assert 6 in lines and 8 in lines
    assert not marker.exists(), "parser must never execute user code"
    assert [o.gate for o in res.circuit.operations][0] == "h"


def test_openqasm2_gate_definitions_broadcast_and_if():
    src = '''OPENQASM 2.0;
include "qelib1.inc";
gate bell a, b { h a; cx a, b; }
qreg q[2]; qreg r[2];
creg c[2];
bell q[0], q[1];
x r;
measure q -> c;
if(c==3) x r[0];
'''
    res = parse_source(src)
    assert res.fidelity == "exact", res.to_dict()
    c = res.circuit
    assert c.num_qubits == 4 and [o.gate for o in c.operations][:4] == ["h", "cx", "x", "x"]
    assert c.operations[-1].condition.value == 3


def test_openqasm_unsupported_is_flagged():
    res = parse_source('OPENQASM 3.0;\ninclude "stdgates.inc";\nqubit[1] q;\nfor int i in [0:2] { x q[0]; }\nh q[0];\n')
    assert res.fidelity == "partial" and res.unsupported[0]["line"] == 4


def test_cirq_parsing():
    src = '''import cirq
q = cirq.LineQubit.range(3)
circuit = cirq.Circuit()
circuit.append(cirq.H(q[0]))
circuit.append([cirq.CNOT(q[i], q[i + 1]) for i in range(2)])
circuit.append(cirq.rx(0.5).on(q[2]))
circuit.append(cirq.Z(q[1]) ** 0.25)
circuit.append(cirq.measure(*q, key="m"))
'''
    res = parse_source(src)
    assert res.fidelity == "exact", res.to_dict()
    assert [o.gate for o in res.circuit.operations] == ["h", "cx", "cx", "rx", "t", "measure", "measure", "measure"]


def test_pennylane_parsing_with_observables_and_bindings():
    src = '''import pennylane as qml
dev = qml.device("default.qubit", wires=2)
@qml.qnode(dev)
def circuit(x):
    qml.RY(x, wires=0)
    qml.CNOT(wires=[0, 1])
    return qml.expval(qml.PauliZ(0) @ qml.PauliZ(1))
circuit(0.4)
'''
    res = parse_source(src)
    assert res.fidelity == "exact"
    assert res.circuit.parameters == {"x": 0.4}
    assert res.circuit.metadata["observables"][0]["paulis"] == [("Z", 0), ("Z", 1)]


def test_generated_pennylane_bit_order_matches_qsir():
    c = Circuit(2, 2)
    c.add("x", [0]); c.add("measure", [0], clbits=[0]); c.add("measure", [1], clbits=[1])
    code = generate(c, "pennylane").code
    assert "wires=[1, 0]" in code  # highest classical bit first → PennyLane prints '01' like Q-Studio


def test_unknown_framework():
    assert parse_source("print('hello')").fidelity == "unsupported"
