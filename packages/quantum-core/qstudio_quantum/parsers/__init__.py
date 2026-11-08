"""Code → QSIR front-ends."""
from .common import ConversionResult, ParseError
from .openqasm import parse_openqasm
from .python_frontends import detect_framework, parse_cirq, parse_pennylane, parse_qiskit

PARSERS = {
    "openqasm": parse_openqasm,
    "qiskit": parse_qiskit,
    "cirq": parse_cirq,
    "pennylane": parse_pennylane,
}


def parse_source(src: str, framework: str | None = None) -> ConversionResult:
    fw = framework or detect_framework(src)
    if fw in ("openqasm2", "openqasm3", "qasm"):
        fw = "openqasm"
    if fw not in PARSERS:
        res = ConversionResult(framework=fw or "unknown", circuit=None, fidelity="unsupported")
        res.warnings.append({"line": None, "message": "Could not detect a supported framework (Qiskit, Cirq, "
                             "PennyLane or OpenQASM)."})
        return res
    return PARSERS[fw](src)


__all__ = ["ConversionResult", "ParseError", "parse_source", "detect_framework", "PARSERS"]
