"""Shared types for code → QSIR conversion."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..qsir import Circuit

FIDELITY_ORDER = ["exact", "equivalent", "approximate", "partial", "unsupported"]


@dataclass
class ConversionResult:
    framework: str
    circuit: Circuit | None
    fidelity: str = "exact"
    warnings: list[dict[str, Any]] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    unsupported: list[dict[str, Any]] = field(default_factory=list)

    def degrade(self, level: str) -> None:
        if FIDELITY_ORDER.index(level) > FIDELITY_ORDER.index(self.fidelity):
            self.fidelity = level

    def unsupported_construct(self, line: int | None, construct: str, reason: str) -> None:
        self.unsupported.append({"line": line, "construct": construct.strip()[:200], "reason": reason})
        self.degrade("partial")

    def to_dict(self) -> dict[str, Any]:
        return {
            "framework": self.framework,
            "fidelity": self.fidelity,
            "circuit": self.circuit.to_dict() if self.circuit else None,
            "warnings": self.warnings,
            "assumptions": self.assumptions,
            "unsupported": self.unsupported,
        }


class ParseError(ValueError):
    def __init__(self, message: str, line: int | None = None):
        super().__init__(message if line is None else f"line {line}: {message}")
        self.line = line


# Common alias table shared by all front-ends (lower-case framework names → QSIR).
QASM_ALIASES = {
    "u3": "u", "u": "u", "cnot": "cx", "cx": "cx", "u1": "p", "phase": "p", "p": "p",
    "cu1": "cp", "cphase": "cp", "cp": "cp", "i": "id", "id": "id", "toffoli": "ccx",
    "fredkin": "cswap", "sx": "sx", "sxdg": "sxdg",
}
