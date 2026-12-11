# Post-quantum migration plan

Q-Studio uses crypto-agility interfaces so algorithms can change without changing experiment or authentication data formats.

## Phase 1 — inventory and controls (current)

- Record every cryptographic boundary in `CRYPTOGRAPHIC_INVENTORY.md`.
- Use versioned AES-GCM envelopes and KMS-backed secret storage.
- Hash canonical experiment manifests and sign them with ML-DSA-65 when a deployment key is configured.
- Verify signatures before treating a manifest as trusted.
- Keep unsigned and legacy manifests explicitly labelled.

## Phase 2 — controlled PQC services

- Provision ML-DSA signing keys outside source control, with a key ID and rotation date.
- Provision ML-KEM keys only for Q-Studio-owned services. The helper combines the ML-KEM secret with a negotiated classical secret; it is not a replacement for AWS TLS.
- Add protocol version, algorithm identifiers and key IDs to every wire message.
- Reject unknown algorithms rather than silently downgrading.

## Phase 3 — provider migration

- Track AWS ACM, ALB, CloudFront, RDS and provider SDK support for hybrid TLS/KEM.
- Enable hybrid handshakes only after an independent interoperability and threat-model review.
- Maintain a rollback path to the previous approved algorithm and test both paths in staging.

## Release gates

No release may claim “PQC compliant” solely because ML-DSA or ML-KEM code exists. A release needs passing tests, key-management evidence, TLS capability evidence, threat-model review and an independent security review.
