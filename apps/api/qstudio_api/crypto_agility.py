"""Versioned cryptographic agility primitives for Q-Studio.

The PQC provider is optional at import time so development and existing data
remain usable. Production policy must explicitly enable a configured provider;
there is no silent downgrade from a requested algorithm.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from dataclasses import dataclass
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .security import SecretBox

CRYPTO_POLICY_VERSION = "2026-12"
ML_DSA_ALGORITHM = "ML-DSA-65"
ML_KEM_ALGORITHM = "ML-KEM-768"
AES_GCM_ALGORITHM = "AES-256-GCM"


class CryptoUnavailable(RuntimeError):
    """Raised when a requested PQC provider is not installed or configured."""


def canonical_json(value: Any) -> bytes:
    """Serialize signed content deterministically and without hidden fields."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()


def sha256_digest(value: bytes) -> str:
    return "sha256:" + hashlib.sha256(value).hexdigest()


def _ml_dsa():
    try:
        from pqcrypto.sign import ml_dsa_65
    except ImportError as exc:  # pragma: no cover - exercised in minimal images
        raise CryptoUnavailable("ML-DSA provider is not installed") from exc
    return ml_dsa_65


def _ml_kem():
    try:
        from pqcrypto.kem import ml_kem_768
    except ImportError as exc:  # pragma: no cover - exercised in minimal images
        raise CryptoUnavailable("ML-KEM provider is not installed") from exc
    return ml_kem_768


def ml_dsa_keygen() -> tuple[bytes, bytes]:
    return _ml_dsa().keygen()


def ml_dsa_sign(private_key: bytes, message: bytes) -> bytes:
    return _ml_dsa().sign(private_key, message)


def ml_dsa_verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    try:
        _ml_dsa().verify(public_key, message, signature)
        return True
    except (ValueError, TypeError):
        return False


def ml_kem_keygen() -> tuple[bytes, bytes]:
    return _ml_kem().keygen()


def ml_kem_encapsulate(public_key: bytes) -> tuple[bytes, bytes]:
    return _ml_kem().encaps(public_key)


def ml_kem_decapsulate(private_key: bytes, ciphertext: bytes) -> bytes:
    return _ml_kem().decaps(private_key, ciphertext)


@dataclass(frozen=True)
class SignedManifest:
    manifest: dict[str, Any]
    manifest_hash: str
    signature_algorithm: str | None
    key_id: str | None
    signature: str | None
    verification: str


def sign_manifest(manifest: dict[str, Any], private_key: bytes | None, key_id: str | None) -> SignedManifest:
    payload = canonical_json(manifest)
    digest = sha256_digest(payload)
    if not private_key:
        return SignedManifest(manifest, digest, None, key_id, None, "unsigned")
    signature = ml_dsa_sign(private_key, payload)
    # Signing is not the same as verification: verification is performed by a
    # consumer with the public key and is recorded separately.
    return SignedManifest(manifest, digest, ML_DSA_ALGORITHM, key_id, base64.b64encode(signature).decode(), "signed")


def verify_manifest(signed: SignedManifest, public_key: bytes | None) -> bool:
    if signed.verification not in {"signed", "verified"}:
        return False
    if not public_key or not signed.signature:
        return False
    payload = canonical_json(signed.manifest)
    if sha256_digest(payload) != signed.manifest_hash or signed.signature_algorithm != ML_DSA_ALGORITHM:
        return False
    return ml_dsa_verify(public_key, payload, base64.b64decode(signed.signature))


def configured_manifest_keys() -> tuple[bytes | None, bytes | None, str | None]:
    """Read key material only from injected environment variables, never source."""
    private_b64 = os.environ.get("QSTUDIO_MANIFEST_SIGNING_PRIVATE_KEY_B64", "")
    public_b64 = os.environ.get("QSTUDIO_MANIFEST_SIGNING_PUBLIC_KEY_B64", "")
    key_id = os.environ.get("QSTUDIO_MANIFEST_SIGNING_KEY_ID") or None
    try:
        private = base64.b64decode(private_b64, validate=True) if private_b64 else None
        public = base64.b64decode(public_b64, validate=True) if public_b64 else None
    except (binascii.Error, ValueError) as exc:
        raise CryptoUnavailable("manifest signing key is not valid base64") from exc
    return private, public, key_id


def derive_hybrid_secret(classical_shared_secret: bytes, pq_shared_secret: bytes) -> bytes:
    """Derive one key from both negotiated classical and ML-KEM secrets."""
    return HKDF(
        algorithm=hashes.SHA512(), length=32, salt=None,
        info=b"QSTUDIO-HYBRID-KEM-v1",
    ).derive(classical_shared_secret + pq_shared_secret)


def hybrid_kem(classical_shared_secret: bytes, peer_ml_kem_public: bytes) -> tuple[bytes, bytes]:
    """Return a KEM ciphertext and combined secret for controlled services.

    The classical secret must be supplied by the negotiated protocol. This
    helper deliberately does not invent a TLS handshake or pretend to upgrade
    AWS-managed endpoints.
    """
    ciphertext, pq_secret = ml_kem_encapsulate(peer_ml_kem_public)
    return ciphertext, derive_hybrid_secret(classical_shared_secret, pq_secret)


def envelope_encrypt(key: bytes, plaintext: bytes, associated_data: bytes = b"") -> bytes:
    return SecretBox(key).encrypt(plaintext, associated_data)


def envelope_decrypt(key: bytes, envelope: bytes, associated_data: bytes = b"") -> bytes:
    return SecretBox(key).decrypt(envelope, associated_data)
