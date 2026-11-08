"""Gate catalogue for Q-Studio.

Matrix convention: for a gate acting on the qubit list ``[q0, q1, ...]`` the
matrix is written in the textbook ("big-endian over the listed qubits") basis,
i.e. ``q0`` is the most significant bit of the matrix row/column index.  For
``cx`` with qubits ``[control, target]`` this yields the familiar
``diag(I, X)`` CNOT matrix.  The simulator maps listed qubits onto tensor axes,
so this convention is independent of the global little-endian bitstring
ordering used for measurement results.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Sequence

import numpy as np

SQ2 = 1.0 / np.sqrt(2.0)
I2 = np.eye(2, dtype=complex)
X = np.array([[0, 1], [1, 0]], dtype=complex)
Y = np.array([[0, -1j], [1j, 0]], dtype=complex)
Z = np.array([[1, 0], [0, -1]], dtype=complex)
H = SQ2 * np.array([[1, 1], [1, -1]], dtype=complex)


def _phase(lam: float) -> np.ndarray:
    return np.array([[1, 0], [0, np.exp(1j * lam)]], dtype=complex)


def _rx(t: float) -> np.ndarray:
    c, s = np.cos(t / 2), np.sin(t / 2)
    return np.array([[c, -1j * s], [-1j * s, c]], dtype=complex)


def _ry(t: float) -> np.ndarray:
    c, s = np.cos(t / 2), np.sin(t / 2)
    return np.array([[c, -s], [s, c]], dtype=complex)


def _rz(t: float) -> np.ndarray:
    return np.array([[np.exp(-1j * t / 2), 0], [0, np.exp(1j * t / 2)]], dtype=complex)


def _u(theta: float, phi: float, lam: float) -> np.ndarray:
    # OpenQASM 3 / Qiskit U(theta, phi, lambda) definition.
    c, s = np.cos(theta / 2), np.sin(theta / 2)
    return np.array(
        [[c, -np.exp(1j * lam) * s], [np.exp(1j * phi) * s, np.exp(1j * (phi + lam)) * c]],
        dtype=complex,
    )


def controlled(u: np.ndarray, n_controls: int = 1) -> np.ndarray:
    """Return the controlled version of ``u`` with controls as the leading qubits."""
    dim_u = u.shape[0]
    dim = dim_u * (2**n_controls)
    out = np.eye(dim, dtype=complex)
    out[dim - dim_u :, dim - dim_u :] = u
    return out


SWAP = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 1]], dtype=complex)
ISWAP = np.array([[1, 0, 0, 0], [0, 0, 1j, 0], [0, 1j, 0, 0], [0, 0, 0, 1]], dtype=complex)
SX = 0.5 * np.array([[1 + 1j, 1 - 1j], [1 - 1j, 1 + 1j]], dtype=complex)
ECR = SQ2 * np.array(
    [[0, 1, 0, 1j], [1, 0, -1j, 0], [0, 1j, 0, 1], [-1j, 0, 1, 0]], dtype=complex
)


def _rxx(t: float) -> np.ndarray:
    return _expm_pauli(np.kron(X, X), t)


def _ryy(t: float) -> np.ndarray:
    return _expm_pauli(np.kron(Y, Y), t)


def _rzz(t: float) -> np.ndarray:
    return _expm_pauli(np.kron(Z, Z), t)


def _expm_pauli(p: np.ndarray, t: float) -> np.ndarray:
    # exp(-i t/2 P) for a Pauli string P with P^2 = I.
    return np.cos(t / 2) * np.eye(p.shape[0], dtype=complex) - 1j * np.sin(t / 2) * p


@dataclass(frozen=True)
class GateSpec:
    name: str
    num_qubits: int
    num_params: int
    label: str
    family: str
    matrix: Callable[..., np.ndarray] | None
    num_controls: int = 0
    description: str = ""
    param_names: Sequence[str] = field(default_factory=tuple)
    clifford: bool = False

    def unitary(self, params: Sequence[float] = ()) -> np.ndarray:
        if self.matrix is None:
            raise ValueError(f"'{self.name}' is not a unitary operation")
        return self.matrix(*params)


def _const(m: np.ndarray) -> Callable[[], np.ndarray]:
    return lambda: m


GATES: dict[str, GateSpec] = {}


def _reg(spec: GateSpec) -> None:
    GATES[spec.name] = spec


# Single-qubit
_reg(GateSpec("id", 1, 0, "I", "pauli", _const(I2), description="Identity", clifford=True))
_reg(GateSpec("x", 1, 0, "X", "pauli", _const(X), description="Pauli-X (bit flip)", clifford=True))
_reg(GateSpec("y", 1, 0, "Y", "pauli", _const(Y), description="Pauli-Y", clifford=True))
_reg(GateSpec("z", 1, 0, "Z", "pauli", _const(Z), description="Pauli-Z (phase flip)", clifford=True))
_reg(GateSpec("h", 1, 0, "H", "hadamard", _const(H), description="Hadamard", clifford=True))
_reg(GateSpec("s", 1, 0, "S", "phase", _const(_phase(np.pi / 2)), description="Phase gate S = sqrt(Z)", clifford=True))
_reg(GateSpec("sdg", 1, 0, "S†", "phase", _const(_phase(-np.pi / 2)), description="Inverse S", clifford=True))
_reg(GateSpec("t", 1, 0, "T", "phase", _const(_phase(np.pi / 4)), description="T = fourth root of Z"))
_reg(GateSpec("tdg", 1, 0, "T†", "phase", _const(_phase(-np.pi / 4)), description="Inverse T"))
_reg(GateSpec("sx", 1, 0, "√X", "phase", _const(SX), description="Square root of X", clifford=True))
_reg(GateSpec("sxdg", 1, 0, "√X†", "phase", _const(SX.conj().T), description="Inverse square root of X", clifford=True))
_reg(GateSpec("p", 1, 1, "P", "phase", _phase, description="Phase rotation diag(1, e^{iλ})", param_names=("lambda",)))
_reg(GateSpec("rx", 1, 1, "RX", "rotation", _rx, description="Rotation about X: exp(-iθX/2)", param_names=("theta",)))
_reg(GateSpec("ry", 1, 1, "RY", "rotation", _ry, description="Rotation about Y: exp(-iθY/2)", param_names=("theta",)))
_reg(GateSpec("rz", 1, 1, "RZ", "rotation", _rz, description="Rotation about Z: exp(-iθZ/2)", param_names=("theta",)))
_reg(GateSpec("u", 1, 3, "U", "rotation", _u, description="General single-qubit U(θ, φ, λ)", param_names=("theta", "phi", "lambda")))
# Two-qubit
_reg(GateSpec("cx", 2, 0, "CX", "two-qubit", _const(controlled(X)), 1, "Controlled-X (CNOT)", clifford=True))
_reg(GateSpec("cy", 2, 0, "CY", "two-qubit", _const(controlled(Y)), 1, "Controlled-Y", clifford=True))
_reg(GateSpec("cz", 2, 0, "CZ", "two-qubit", _const(controlled(Z)), 1, "Controlled-Z", clifford=True))
_reg(GateSpec("ch", 2, 0, "CH", "two-qubit", _const(controlled(H)), 1, "Controlled-Hadamard"))
_reg(GateSpec("swap", 2, 0, "SWAP", "two-qubit", _const(SWAP), description="Swap two qubits", clifford=True))
_reg(GateSpec("iswap", 2, 0, "iSWAP", "interaction", _const(ISWAP), description="iSWAP interaction", clifford=True))
_reg(GateSpec("ecr", 2, 0, "ECR", "interaction", _const(ECR), description="Echoed cross-resonance", clifford=True))
_reg(GateSpec("crx", 2, 1, "CRX", "controlled-rotation", lambda t: controlled(_rx(t)), 1, "Controlled RX", ("theta",)))
_reg(GateSpec("cry", 2, 1, "CRY", "controlled-rotation", lambda t: controlled(_ry(t)), 1, "Controlled RY", ("theta",)))
_reg(GateSpec("crz", 2, 1, "CRZ", "controlled-rotation", lambda t: controlled(_rz(t)), 1, "Controlled RZ", ("theta",)))
_reg(GateSpec("cp", 2, 1, "CP", "controlled-rotation", lambda t: controlled(_phase(t)), 1, "Controlled phase", ("lambda",)))
_reg(GateSpec("rxx", 2, 1, "RXX", "interaction", _rxx, description="exp(-iθ X⊗X/2)", param_names=("theta",)))
_reg(GateSpec("ryy", 2, 1, "RYY", "interaction", _ryy, description="exp(-iθ Y⊗Y/2)", param_names=("theta",)))
_reg(GateSpec("rzz", 2, 1, "RZZ", "interaction", _rzz, description="exp(-iθ Z⊗Z/2)", param_names=("theta",)))
# Three-qubit
_reg(GateSpec("ccx", 3, 0, "CCX", "multi-qubit", _const(controlled(X, 2)), 2, "Toffoli"))
_reg(GateSpec("cswap", 3, 0, "CSWAP", "multi-qubit", _const(controlled(SWAP, 1)), 1, "Fredkin (controlled swap)"))
# Non-unitary directives
_reg(GateSpec("measure", 1, 0, "M", "measurement", None, description="Projective Z-basis measurement into a classical bit"))
_reg(GateSpec("reset", 1, 0, "|0⟩", "measurement", None, description="Reset qubit to |0⟩"))
_reg(GateSpec("barrier", -1, 0, "▏", "directive", None, description="Compiler barrier (no physical effect in simulation)"))

NON_UNITARY = {"measure", "reset", "barrier"}
TWO_QUBIT_FAMILY = {g for g, s in GATES.items() if s.num_qubits == 2}


def gate_catalogue() -> list[dict]:
    """Serializable catalogue for the UI gate palette and gate inspector."""
    out = []
    for g in GATES.values():
        entry = {
            "name": g.name,
            "label": g.label,
            "family": g.family,
            "num_qubits": g.num_qubits,
            "num_params": g.num_params,
            "param_names": list(g.param_names),
            "num_controls": g.num_controls,
            "description": g.description,
            "clifford": g.clifford,
        }
        if g.matrix is not None and g.num_params == 0:
            m = g.unitary()
            entry["matrix"] = [[[float(v.real), float(v.imag)] for v in row] for row in m]
        out.append(entry)
    return out
