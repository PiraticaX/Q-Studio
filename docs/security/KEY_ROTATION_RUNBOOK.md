# Cryptographic key rotation runbook

1. Create a new ML-DSA key pair in an approved offline or managed environment.
2. Record the public-key fingerprint, key ID, owner, creation time and planned retirement date.
3. Add the private and public keys to the deployment secret using a staged secret version. Never commit either key.
4. Deploy workers with the new key ID while retaining the previous public key for verification of historical manifests.
5. Verify new manifests through `GET /api/v1/jobs/{job_id}/manifest` and confirm `verification_status=verified`.
6. After the retention period, remove the retired private key. Keep the retired public key only as long as historical verification requires.
7. Record the change in the audit log and security review register.

AES/KMS rotation follows the same staged approach: new writes use the new key version, old versions remain decrypt-only until retention expires.
