# PQC compatibility matrix

| Component | ML-DSA-65 | ML-KEM-768 | Deployment note |
| --- | --- | --- | --- |
| API manifest verification | Yes | No | Public verification key is injected as configuration |
| Worker manifest signing | Yes | No | Private key must be injected from a managed secret |
| Q-Studio-controlled service channel | Optional | Yes, hybrid | Requires an agreed protocol and classical shared secret |
| Browser clients | No direct private-key operation | No direct private-key operation | Browser receives verified metadata; it never receives signing secrets |
| AWS ALB/ACM/RDS/SES | Not asserted | Not asserted | Provider-managed; assess independently |

The matrix is a design and test boundary, not a certification statement.
