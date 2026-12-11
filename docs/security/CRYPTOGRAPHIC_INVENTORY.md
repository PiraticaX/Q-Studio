# Q-Studio cryptographic inventory

Last reviewed: 2026-12-11. This inventory records what Q-Studio actually uses; it is not a compliance certification.

| Boundary | Current primitive | Key protection | PQC status | Owner/action |
| --- | --- | --- | --- | --- |
| Application envelopes | AES-256-GCM via `SecretBox` | 32-byte key injected from Secrets Manager/KMS-backed task secret | Ready; versioned envelope API | Rotate keys and retain decrypt-only key versions |
| Passwords | Argon2id (application password hashing) | Salted one-way hashes | Not applicable | Keep parameters under review |
| TLS at AWS ALB | AWS-managed ACM certificate, `ELBSecurityPolicy-TLS13-1-2-2021-06` | ACM/private AWS key | Classical TLS termination; PQ/hybrid availability depends on AWS service support | Re-assess every provider release |
| Experiment integrity | SHA-256 manifest digest + optional ML-DSA-65 signature | ML-DSA private key is deployment secret; public key is verifier config | Implemented behind crypto-agility interface | Provision key through a managed secret before enabling signed status |
| Controlled service key agreement | ML-KEM-768 combined with a caller-supplied classical shared secret | Protocol-specific KDF; no TLS interception | Available for Q-Studio-controlled services only | Define and review the wire protocol before use |
| AWS storage | S3, RDS, ECR and logs encrypted with AWS KMS where configured | KMS key policy + IAM delegation | PQC is not asserted for KMS internals | Verify key rotation and least privilege |

Unknown or provider-managed cryptography is recorded as **not assessed**, never assumed post-quantum.
