# Post-Quantum Security Position

Q-Studio follows a risk-based transition plan and does not claim NIST certification. PQC support must be provided by audited, production-grade libraries or managed services; experimental algorithms are not silently substituted into authentication or data protection.

## Standards evaluated

- **ML-KEM (FIPS 203):** key establishment where the terminating protocol and runtime support it.
- **ML-DSA (FIPS 204):** signatures where signing and verification infrastructure support it.
- **SLH-DSA (FIPS 205):** hash-based signature option for high-assurance, slower signing use cases.

During transition, prefer hybrid classical/PQC key establishment and signatures where supported. Continue using strong approved classical algorithms for components that cannot yet negotiate PQC, and document that limitation rather than claiming unsupported protection.

## Q-Studio controls

TLS is terminated through the approved AWS/load-balancer configuration with HTTPS enforcement and secure cookies. Passwords use memory-hard hashing; sessions, verification links and OTPs use random, short-lived, single-use tokens; application secrets are delivered through Secrets Manager; S3, RDS and Terraform state use managed encryption; IAM and Braket roles use least privilege and ExternalId validation.

Before enabling a PQC primitive in production, record its library/version, key encoding, rotation plan, interoperability test, rollback plan and performance impact. Re-run dependency, container, TLS, secret-leakage and authentication tests for every change.

This document is an engineering position, not a legal or certification statement. Review against current NIST guidance and qualified security counsel before making compliance claims.
