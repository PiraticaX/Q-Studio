"""Framework starter templates for new projects."""
from __future__ import annotations

QISKIT_MAIN = '''"""Bell state with Qiskit.

Q-Studio extracts the circuit statically (no code is executed to build the
diagram) and runs it on the selected simulator. With Qiskit installed in the
worker image you can also run this file natively.
"""
from qiskit import QuantumCircuit

qc = QuantumCircuit(2, 2, name="bell")
qc.h(0)
qc.cx(0, 1)
qc.measure([0, 1], [0, 1])

print(qc)
'''

PENNYLANE_MAIN = '''"""Parameterised two-qubit circuit with PennyLane."""
import pennylane as qml
import numpy as np

dev = qml.device("default.qubit", wires=2, shots=1024)


@qml.qnode(dev)
def circuit(theta):
    qml.Hadamard(wires=0)
    qml.RY(theta, wires=1)
    qml.CNOT(wires=[0, 1])
    return qml.probs(wires=[0, 1])


print(circuit(np.pi / 3))
'''

CIRQ_MAIN = '''"""GHZ state with Cirq."""
import cirq

q = cirq.LineQubit.range(3)
circuit = cirq.Circuit()
circuit.append(cirq.H(q[0]))
circuit.append(cirq.CNOT(q[0], q[1]))
circuit.append(cirq.CNOT(q[1], q[2]))
circuit.append(cirq.measure(*q, key="m"))

print(circuit)
'''

QASM_MAIN = '''OPENQASM 2.0;
include "qelib1.inc";

// Three-qubit GHZ state
qreg q[3];
creg c[3];
h q[0];
cx q[0], q[1];
cx q[1], q[2];
measure q -> c;
'''

PYTHON_MAIN = '''"""Plain Python with NumPy — runs in the isolated sandbox."""
import numpy as np

h = np.array([[1, 1], [1, -1]]) / np.sqrt(2)
state = h @ np.array([1, 0])
print("H|0> =", state)
print("probabilities:", np.abs(state) ** 2)
'''

README = """# {name}

Created with **Q-Studio by QIRIS**.

* `src/` — source files (open them in the editor and press **Run**).
* Circuits, experiments and results are stored in the project and appear in the
  Circuit Designer, Simulation Lab and Experiments views.
"""

TEMPLATES = {
    "blank": {"framework": "qiskit", "files": {"README.md": README}},
    "qiskit": {"framework": "qiskit", "files": {"src/main.py": QISKIT_MAIN, "README.md": README}},
    "pennylane": {"framework": "pennylane", "files": {"src/main.py": PENNYLANE_MAIN, "README.md": README}},
    "cirq": {"framework": "cirq", "files": {"src/main.py": CIRQ_MAIN, "README.md": README}},
    "openqasm": {"framework": "openqasm", "files": {"src/main.qasm": QASM_MAIN, "README.md": README}},
    "python": {"framework": "python", "files": {"src/main.py": PYTHON_MAIN, "README.md": README}},
}


def template_files(template: str, name: str) -> tuple[str, dict[str, str]]:
    t = TEMPLATES.get(template, TEMPLATES["blank"])
    return t["framework"], {p: c.replace("{name}", name) for p, c in t["files"].items()}
