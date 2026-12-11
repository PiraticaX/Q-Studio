# Cryptographic incident runbook

If a signing key, KMS key, secret or PQC implementation is suspected to be compromised:

1. Disable the affected key for new signing/encryption immediately.
2. Preserve logs, manifest rows, key IDs and deployment identifiers.
3. Rotate the key and deploy the approved replacement.
4. Mark affected manifests `invalid` or `legacy` through a reviewed migration; never silently rewrite history.
5. Notify workspace owners and assess whether experiment results or personal data were exposed.
6. Run the PQC/security test suite and obtain independent review before restoring normal release status.
