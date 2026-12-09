"""High-level execution entry point used by the worker (static QSIR path)."""
from __future__ import annotations

import hashlib
import platform
import sys
from typing import Any

import numpy as np

from . import __version__
from .parsers import parse_source
from .qsir import Circuit
from .simulator import NoiseModel, RunOptions, _apply_sv, run


def environment_manifest() -> dict[str, Any]:
    import scipy
    frameworks = {}
    for mod in ("qiskit", "qiskit_aer", "pennylane", "cirq"):
        try:
            m = __import__(mod)
            frameworks[mod] = getattr(m, "__version__", "installed")
        except Exception:
            frameworks[mod] = None
    return {"python": sys.version.split()[0], "platform": platform.platform(), "numpy": np.__version__,
            "scipy": scipy.__version__, "qstudio_quantum": __version__, "frameworks": frameworks}


def observables(result: dict[str, Any], circuit: Circuit) -> list[dict[str, Any]] | None:
    obs = circuit.metadata.get("observables")
    sv = result.get("statevector")
    if not obs:
        return None
    if sv is None:
        return [{"observable": o, "value": None, "note": "Exact expectation needs a pure simulator state"} for o in obs]
    n = circuit.num_qubits
    vec = np.array([complex(a, b) for a, b in sv]).reshape((2,) * n)
    pm = {"X": np.array([[0, 1], [1, 0]], dtype=complex), "Y": np.array([[0, -1j], [1j, 0]]),
          "Z": np.diag([1, -1]).astype(complex), "I": np.eye(2, dtype=complex)}
    out = []
    for o in obs:
        phi = vec
        for p, w in o["paulis"]:
            phi = _apply_sv(phi, pm[p], [w], n)
        ev = float(np.real(np.vdot(vec.reshape(-1), phi.reshape(-1))))
        label = " ⊗ ".join(f"{p}{w}" for p, w in o["paulis"])
        out.append({"observable": label, "kind": o["kind"], "value": ev if o["kind"] == "expval" else 1 - ev * ev,
                    "line": o.get("line")})
    return out


def execute(spec: dict[str, Any]) -> dict[str, Any]:
    """Run a circuit or statically convertible source on the native simulator."""
    conversion = None
    if spec.get("circuit"):
        circuit = Circuit.from_dict(spec["circuit"])
    else:
        src = spec.get("source") or ""
        conv = parse_source(src, spec.get("framework"))
        conversion = conv.to_dict()
        conversion.pop("circuit", None)
        if conv.circuit is None:
            return {"ok": False, "error": "No executable circuit could be extracted statically.",
                    "conversion": conversion}
        if conv.fidelity in ("partial", "unsupported") and not spec.get("allow_partial"):
            return {"ok": False, "error": "Static extraction is partial: some constructs are not representable. "
                    "Fix the reported lines, run in native SDK mode, or allow partial execution.",
                    "conversion": conversion, "circuit": conv.circuit.to_dict()}
        circuit = conv.circuit
    shots = int(spec.get("shots", circuit.metadata.get("shots") or 1024))
    res = run(circuit, RunOptions(shots=shots, seed=spec.get("seed"), method=spec.get("method", "auto"),
                                  noise=NoiseModel.from_dict(spec.get("noise")),
                                  parameter_bindings={k: float(v) for k, v in (spec.get("parameter_bindings") or {}).items()}))
    res["observables"] = observables(res, circuit)
    return {"ok": True, "result": res, "circuit": circuit.to_dict(), "circuit_hash": circuit.content_hash(),
            "conversion": conversion, "environment": environment_manifest(),
            "source_hash": "sha256:" + hashlib.sha256((spec.get("source") or "").encode()).hexdigest()
            if spec.get("source") else None}
