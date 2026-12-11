# AWS TLS and PQC capability assessment

## Observed configuration

- Public traffic terminates at the AWS Application Load Balancer.
- The Terraform stack selects `ELBSecurityPolicy-TLS13-1-2-2021-06`.
- ACM manages the certificate for `q-studio.qiris.in`.
- Service-to-service traffic is private VPC traffic; it is not automatically PQC just because the public listener uses TLS 1.3.

## What is not claimed

AWS-managed ACM, ALB, RDS, KMS and SES internals are outside Q-Studio’s cryptographic implementation boundary. Their post-quantum or hybrid support must be confirmed from current AWS documentation and service configuration before making a claim.

## Review procedure

1. Capture the active listener security policy and certificate ARN from the production account.
2. Check AWS release notes for hybrid TLS/PQC support for each managed endpoint.
3. Test a controlled client handshake in staging; record negotiated protocol and cipher.
4. Repeat after every AWS policy or certificate change.

Until those checks pass, Q-Studio describes itself as crypto-agile and PQC-ready for its controlled signing/KEM boundaries, not as end-to-end PQC compliant.
