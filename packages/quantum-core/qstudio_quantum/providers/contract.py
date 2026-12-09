"""Canonical result contract for provider executions (``qstudio.result/1``).

Every adapter that returns hardware (or managed-simulator) results converts the
provider's own format into this document before Q-Studio stores it.  The
contract is deliberately narrow:

* ``counts`` are integer measurement tallies exactly as the provider reported
  them (re-keyed to Q-Studio's bit order).  They are never rescaled,
  smoothed, padded or synthesised.
* ``probabilities`` is only present when the provider itself reported
  probabilities (some devices do this instead of per-shot samples).  Q-Studio
  never converts probabilities into counts.
* Hardware results never carry a statevector, density matrix or Bloch vectors:
  those are not observable on hardware and are not derived from counts.
* Bit order: classical bit 0 is the right-most character of every bitstring
  (the same convention as Q-Studio's simulator and Qiskit).
* ``raw`` keeps a compact, secret-free copy of the provider metadata so the
  normalisation can be audited.
"""
from __future__ import annotations

import re
import time
from typing import Any

from ..qsir import Circuit, is_dynamic

RESULT_SCHEMA = "qstudio.result/1"
BIT_ORDER = "classical bit 0 is the right-most character"
_BITSTRING = re.compile(r"^[01]+$")


class ResultContractError(ValueError):
    """The provider payload cannot be represented faithfully in the contract."""


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def measurement_map(circuit: Circuit) -> dict[int, int] | None:
    """Return ``{clbit: qubit}`` for terminal measurements.

    ``None`` means the classical register cannot be reconstructed from
    per-qubit measurement records without guessing (dynamic circuits, a
    classical bit written twice, or a qubit measured twice).
    """
    if is_dynamic(circuit):
        return None
    out: dict[int, int] = {}
    seen_qubits: set[int] = set()
    for op in circuit.operations:
        if op.gate != "measure":
            continue
        c, q = op.clbits[0], op.qubits[0]
        if c in out or q in seen_qubits:
            return None
        out[c] = q
        seen_qubits.add(q)
    return out


def validate_counts(counts: dict[str, Any], expected_bits: int | None = None) -> dict[str, int]:
    """Validate integer tallies keyed by equal-length bitstrings."""
    if not isinstance(counts, dict) or not counts:
        raise ResultContractError("The provider returned no measurement counts")
    width = None
    clean: dict[str, int] = {}
    for k, v in counts.items():
        if not isinstance(k, str) or not _BITSTRING.match(k):
            raise ResultContractError(f"Invalid bitstring key {k!r}")
        if width is None:
            width = len(k)
        elif len(k) != width:
            raise ResultContractError("Bitstrings have inconsistent widths")
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ResultContractError(f"Count for {k} is not a non-negative integer")
        clean[k] = clean.get(k, 0) + v
    if expected_bits is not None and width != expected_bits:
        raise ResultContractError(f"Expected {expected_bits}-bit outcomes, provider returned {width}-bit outcomes")
    return clean


def validate_probabilities(probs: dict[str, Any]) -> dict[str, float]:
    if not isinstance(probs, dict) or not probs:
        raise ResultContractError("The provider returned no probabilities")
    clean: dict[str, float] = {}
    for k, v in probs.items():
        if not isinstance(k, str) or not _BITSTRING.match(k):
            raise ResultContractError(f"Invalid bitstring key {k!r}")
        fv = float(v)
        if fv < 0 or fv > 1 + 1e-9:
            raise ResultContractError(f"Probability for {k} is outside [0, 1]")
        clean[k] = fv
    total = sum(clean.values())
    if abs(total - 1.0) > 1e-3:
        raise ResultContractError(f"Provider probabilities sum to {total:.6f}, not 1")
    return clean


def hardware_result(*, provider_id: str, backend: str, provider_job_id: str, shots_requested: int,
                    counts: dict[str, int] | None = None, probabilities: dict[str, float] | None = None,
                    num_clbits: int | None = None, raw_status: str, executed_on: str = "hardware",
                    register_counts: dict[str, dict[str, int]] | None = None,
                    mapping: str, provider_metadata: dict[str, Any] | None = None,
                    calibration_ref: str | None = None) -> dict[str, Any]:
    """Build a validated ``qstudio.result/1`` document."""
    if counts is None and probabilities is None:
        raise ResultContractError("A result needs provider counts or provider probabilities")
    clean_counts = validate_counts(counts, num_clbits) if counts is not None else None
    clean_probs = validate_probabilities(probabilities) if probabilities is not None else None
    shots_observed = sum(clean_counts.values()) if clean_counts else None
    width = len(next(iter((clean_counts or clean_probs)))) if (clean_counts or clean_probs) else None
    return {
        "schema": RESULT_SCHEMA,
        "source": executed_on,                      # "hardware" | "provider_simulator"
        "provider_id": provider_id,
        "backend": backend,
        "provider_job_id": provider_job_id,
        "shots": shots_requested,
        "shots_observed": shots_observed,
        "counts": clean_counts,
        "probabilities": None,                      # exact probabilities are simulator-only
        "provider_probabilities": clean_probs,      # reported by the provider, not derived
        "register_counts": register_counts,
        "num_clbits": width,
        "bit_order": BIT_ORDER,
        "mapping": mapping,
        "state_available": False,
        "statevector": None,
        "density_matrix": None,
        "raw_status": raw_status,
        "retrieved_at": now_iso(),
        "calibration_snapshot_id": calibration_ref,
        "provider_metadata": provider_metadata or {},
        "method": f"{provider_id}:{backend}",
        "num_qubits": None,
        "metrics": None,
        "seed": None,
    }


def distribution(result: dict[str, Any]) -> tuple[dict[str, float], str] | tuple[None, str]:
    """Distribution used for comparisons and where it came from."""
    counts = result.get("counts") or {}
    total = sum(counts.values()) if counts else 0
    if total:
        return {k: v / total for k, v in counts.items()}, "counts"
    if result.get("provider_probabilities"):
        return dict(result["provider_probabilities"]), "provider probabilities"
    if result.get("probabilities"):
        return dict(result["probabilities"]), "exact probabilities (simulator)"
    return None, "none"


_SECRET_KEYS = re.compile(r"(secret|token|password|api[_-]?key|authorization|credential|session|signature)", re.I)


def scrub(obj: Any, secrets: list[str] | None = None, depth: int = 0) -> Any:
    """Remove secret-looking keys and known secret values from provider payloads."""
    secrets = [s for s in (secrets or []) if s and len(s) >= 4]
    if depth > 12:
        return None
    if isinstance(obj, dict):
        return {k: ("•••redacted•••" if _SECRET_KEYS.search(str(k)) else scrub(v, secrets, depth + 1)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v, secrets, depth + 1) for v in obj[:5000]]
    if isinstance(obj, str):
        for s in secrets:
            obj = obj.replace(s, "•••redacted•••")
        return obj[:20000]
    return obj


def redact_text(text: str, secrets: list[str]) -> str:
    for s in secrets:
        if s and len(s) >= 4:
            text = text.replace(s, "•••redacted•••")
    return text
