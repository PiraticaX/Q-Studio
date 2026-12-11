import os

import pytest

from qstudio_api.crypto_agility import (
    CryptoUnavailable,
    SignedManifest,
    canonical_json,
    derive_hybrid_secret,
    envelope_decrypt,
    envelope_encrypt,
    ml_dsa_keygen,
    ml_dsa_sign,
    ml_dsa_verify,
    ml_kem_decapsulate,
    ml_kem_encapsulate,
    ml_kem_keygen,
    sign_manifest,
    verify_manifest,
)


def test_canonical_json_is_stable():
    assert canonical_json({"b": 2, "a": 1}) == b'{"a":1,"b":2}'


def test_aes256_envelope_round_trip_and_aad_binding():
    key = os.urandom(32)
    envelope = envelope_encrypt(key, b"manifest payload", b"job-1")
    assert envelope_decrypt(key, envelope, b"job-1") == b"manifest payload"
    with pytest.raises(Exception):
        envelope_decrypt(key, envelope, b"job-2")


def test_ml_dsa_manifest_round_trip_and_tamper_detection():
    try:
        public_key, private_key = ml_dsa_keygen()
    except CryptoUnavailable:
        pytest.skip("PQC provider is not installed")
    manifest = {"job_id": "job-1", "source_hash": "sha256:abc", "seed": 7}
    signed = sign_manifest(manifest, private_key, "test-key-1")
    assert signed.verification == "signed"
    assert verify_manifest(signed, public_key)
    tampered = SignedManifest({**manifest, "seed": 8}, signed.manifest_hash,
                              signed.signature_algorithm, signed.key_id, signed.signature, "signed")
    assert not verify_manifest(tampered, public_key)


def test_ml_kem_and_hybrid_secret():
    try:
        public_key, private_key = ml_kem_keygen()
    except CryptoUnavailable:
        pytest.skip("PQC provider is not installed")
    ciphertext, initiator_pq_secret = ml_kem_encapsulate(public_key)
    assert initiator_pq_secret == ml_kem_decapsulate(private_key, ciphertext)
    classical = os.urandom(32)
    assert len(derive_hybrid_secret(classical, initiator_pq_secret)) == 32
