# Security

This document describes Q-Studio's security model, the controls that are implemented, how they were verified, and the known limitations. It is written to be honest about the limitations. The sandbox section in particular separates defence-in-depth from a real isolation boundary.

## 1. Reporting a vulnerability

Email the QIRIS security contact at Aion-IA (`security@<aion-ia-domain>`; set the real address before publication). Do not open a public issue. Include the request ID (`X-Request-Id`) or `diagnostic_id` if you have one.

## 2. Assets and trust boundaries

| Asset | Where it lives | Protection |
|---|---|---|
| User accounts, sessions, API keys | PostgreSQL | Passwords: scrypt. Session tokens and API keys: stored only as SHA-256 hashes |
| Tenant data (projects, files, circuits, results) | PostgreSQL + object storage | RLS per user, RBAC per workspace and organisation, object keys namespaced by workspace |
| Provider credentials (IBM, Braket) | PostgreSQL | AES-256-GCM (`SecretBox`), bound to the credential row ID as associated data; never returned to the browser |
| MFA secrets | PostgreSQL | AES-256-GCM, bound to the user ID |
| Platform secrets (DB passwords, secret key, SMTP, OAuth, payments, AI) | env / AWS Secrets Manager | Never in the frontend bundle, never in git; `.env` is git-ignored |

Trust boundaries:
1. Browser ↔ ALB/API: untrusted input, HTTPS only.
2. API ↔ PostgreSQL: the API role is RLS-restricted.
3. Worker ↔ sandboxed user code: untrusted code.
4. Worker ↔ quantum providers: third-party APIs.
5. Payment webhooks: unauthenticated callers whose signatures must verify.

## 3. Authentication

* **Passwords.** Policy: 12–256 characters, not in the common-password list, must not contain the email's local part, at least 5 distinct characters. Stored as scrypt (N = 2¹⁵, r = 8, p = 1, 16-byte salt, constant-time compare).
* **Lockout.** 5 consecutive failures lock the account for 15 minutes. Failures are committed and audited before the error is returned, so they cannot be rolled back by the error path. Login responses do not reveal whether an email exists.
* **Sessions.** Server-side, random 256-bit tokens, stored hashed. The `qs_session` cookie is `HttpOnly`, `SameSite=Lax`, and `Secure` in deployed environments. Users can list and revoke individual sessions or all sessions. Password reset and password change revoke the other sessions.
* **CSRF.** Every state-changing request authenticated by cookie must send `X-CSRF-Token` matching the session's token, with the double-submit `qs_csrf` cookie. Requests authenticated by API key are not cookie-based and are exempt.
* **Email verification and password reset.** Single-use, hashed, expiring tokens (verification 48 h, reset 1 h). Unverified accounts can only reach a small set of endpoints.
* **MFA.** RFC 6238 TOTP with a ±1-step window. Enabling it requires a valid code; disabling it requires the password and a code. Recovery codes are **not** implemented yet.
* **API keys.** `qsk_` prefix, 256-bit random, shown once, stored as SHA-256, scoped (`read`, `write`, `jobs`, `*`), expiring (default 90 days), revocable, with last-used tracking.
* **Google OIDC.** Authorisation-code flow with `state` and PKCE (`code_verifier` in short-lived HttpOnly cookies), and ID-token signature (Google JWKS, RS256), audience and issuer validation. Enabled only when client credentials are configured. Not tested against Google in this build.

## 4. Authorisation and tenant isolation

* **RBAC.** Roles are owner, admin, billing admin, researcher, developer and viewer, mapped to permissions such as `project.edit` and `job.submit_hardware` in `role_permissions`. They are checked in `services/access.py` for every operation.
* **Row-level security.** The API connects as `qstudio_app` (no `BYPASSRLS`), and every request runs in a transaction with `app.user_id` set locally. Policies restrict every tenant table to rows the user may see. A bug in an application check therefore still cannot return another organisation's data. See [DATABASE_SETUP.md §4](DATABASE_SETUP.md).
* **Enumeration.** Resources in other tenants return **404**, not 403.
* **Worker access.** The worker connects as `qstudio_worker`, also without `BYPASSRLS`, and gets only the table and column access listed in migration 0007.
* **Verification.** `tests/api/test_tenant_isolation.py` attempts cross-organisation reads, writes, job submission, credential use, membership changes and project-ID guessing over HTTP. It also queries the database directly as `qstudio_app` with another user's context. All of these are denied.

## 5. Web application controls

* **Security headers.** Every response carries:
  - A strict CSP: `default-src 'self'`, `script-src 'self'` (no inline scripts), `frame-ancestors 'none'`.
  - `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, `Permissions-Policy` and `Cross-Origin-Opener-Policy`.
  - HSTS in deployed environments.
  - `Cache-Control: no-store` on `/api/*`.
* **Input validation.** Every request body is validated by a Pydantic model with length and size bounds. The maximum body size is 20 MB by default. File paths are normalised and rejected if they are absolute, contain `..`, use reserved names or contain control characters.
* **Rendering.** User content (file contents, comments, names) is rendered as React text nodes. The only raw-HTML insertions are highlight.js output, which escapes its input, and KaTeX output for the built-in algorithm library. KaTeX runs with its default `trust: false`, so `\href`, `\includegraphics` and similar commands are disabled.
* **Project import.** ZIP import has the following limits:
  - At most 2000 entries and 50 MB declared uncompressed size. Python's `zipfile` never reads past an entry's declared size, so ZIP bombs are bounded.
  - Path traversal (`..`), backslashes, symlink entries and absolute paths are rejected, as are entries outside the known layout (`manifest.json`, `files/`, `circuits/`, `experiments/`).
  - The manifest is validated.
  - Nothing is executed on import.
* **Rate limiting.** Limits apply per IP and route class, with a tighter class for auth endpoints. The limiter is in-process, so each API task counts separately. In AWS, WAF adds a global per-IP rate rule and AWS managed rule sets.
* **Errors.** Clients receive a code, a message and a diagnostic ID, never stack traces or SQL. Secrets are redacted from job logs: credentials known to the worker are masked in sandbox output.

## 6. Code execution and the sandbox

User-submitted code is **never executed in the API process**. The API only parses Python source statically, with `ast` and a restricted evaluator that has no `eval`, `exec` or imports. Execution happens only in the worker, inside a separate child process per job:

| Layer | Control |
|---|---|
| Process | New interpreter in isolated mode (`python -I`) and its own session/process group; killed as a group on timeout, cancel or output overrun |
| Identity | When the worker runs as root (container), the child drops to uid/gid 65534 (`nobody`) with no supplementary groups. It cannot read the worker's `/proc/<pid>/environ` or files owned by root |
| Environment | Scrubbed environment: no database URL, no secret key, no AWS credentials variables. Only `PATH`, `HOME`/`TMPDIR` (the job directory), locale and thread limits |
| Resources | `RLIMIT_CPU` (CPU seconds), `RLIMIT_AS` (memory), `RLIMIT_FSIZE` (64 MB per file), `RLIMIT_NOFILE` (256), no core dumps, wall-clock timeout, 2 MB output cap |
| Filesystem | Fresh temporary job directory, deleted afterwards. Writes outside it are blocked by the audit hook |
| Python audit hook | Denies sockets, subprocess/exec/spawn/fork, `ctypes.dlopen`, `os.kill`, symlink/link creation and new audit hooks |
| Container | Worker image runs with the capabilities it needs to drop privileges (compose: `cap_drop: ALL` plus the minimal set, `no-new-privileges`) |
| Network | The worker security group has **no inbound rules**. Outbound is 443 (for provider APIs) and 5432 inside the VPC |

**Known limitations (important).**

1. **Python audit hooks are not a security boundary.** A determined attacker with arbitrary Python can bypass them, for example through C extensions already loaded before the hook was installed, or by corrupting interpreter state. Treat the hook as defence-in-depth only.
2. **No network namespace.** The child shares the worker task's network. The audit hook blocks Python sockets, but if it were bypassed, user code could reach the internet on 443 and the database port inside the VPC. It still has no database credentials, because they are not in its environment, and it cannot read the parent's environment.
3. **No seccomp or namespaces (yet).** Fargate does not allow custom seccomp profiles, user namespaces or nested containers. A kernel exploit inside the child would compromise the worker task, which holds the worker database credentials and the secret key.
4. **Shared task.** Jobs run one at a time per worker task, but successive jobs from different tenants run in the same task. A compromise could persist within that task until it is replaced.

**Recommendation before accepting untrusted public users for "run natively" (SDK Python execution):** move native execution to a dedicated execution tier with a real isolation boundary, keeping the claim/result protocol unchanged. Options include Firecracker micro-VMs, gVisor (runsc) on EKS/EC2, or one short-lived Fargate task per job with no secrets and egress restricted to provider endpoints only. Workers would then hand only a job spec to the tier and receive only the result JSON. Simulation of QSIR circuits (the default "Run" path) does not execute user code at all.

Verification: `tests/worker/test_sandbox_unit.py` checks the scrubbed environment, wall-clock timeout, CPU limit, memory limit, output cap, cancellation and blocked subprocesses. `tests/api/test_projects_jobs.py` submits native jobs through the full API → queue → worker → sandbox pipeline and asserts three things: `DATABASE_URL` is absent, socket connections are blocked, and writes outside the job directory are blocked. It also checks that an infinite loop ends as `timed_out`/`failed`, and that a missing SDK is reported as `sdk_not_installed`.

## 7. Secrets management

* `.env.example` contains no values. `.env`, `terraform.tfvars` and `backend.hcl` are git-ignored.
* In AWS, ECS injects every secret from Secrets Manager (KMS-encrypted) at task start. Task definitions contain only ARNs.
* `QSTUDIO_SECRET_KEY` (32 random bytes) is required in every deployed environment, and the app refuses to start without it. It keys the AES-GCM `SecretBox` for provider credentials and MFA secrets. Rotating it requires re-encrypting those rows, and a rotation command is not implemented yet. Keep the secret stable and back it up with the database.
* Terraform-generated passwords also live in Terraform state. Restrict access to the state bucket.
* The frontend is built with **no** environment variables and talks only to its own origin.

## 8. Payments and billing integrity

* Plan changes to paid plans create a checkout session with the provider. The subscription becomes `active` only when a webhook with a valid HMAC signature (Stripe `Stripe-Signature`, Razorpay `X-Razorpay-Signature`) is processed by `app_apply_subscription`.
* The browser cannot mark anything as paid. Quotas such as projects, jobs per month and seats are enforced server-side from the database.
* Webhook handling is idempotent: subscriptions are upserted on the provider subscription ID, and invoices on the provider invoice ID, so replayed or duplicated events do not double-apply.

## 9. AI Copilot

The Copilot is disabled unless `ANTHROPIC_API_KEY` and `QSTUDIO_COPILOT_MODEL` are set; the UI then says it is not configured. Each user must record consent before any project content is sent. Requests include only the context the user selects. Responses are shown as suggestions and never auto-applied or executed. Messages are stored per project under RLS.

## 10. Audit logging

Security-relevant events are written to `audit_logs` with actor, IP, user agent and request ID, and are visible to organisation admins and to the user for their own events. Examples:
- login success and failure, lockout, MFA changes, password changes
- session and API-key creation and revocation
- membership and role changes, invitations
- provider credential changes
- plan changes, exports and imports, project deletion

## 11. Infrastructure

* The only internet-facing component is the ALB (TLS 1.2+/1.3 policy) with WAF.
* PostgreSQL and the workers are private: no public IPs, no inbound rules from the internet.
* RDS uses `force_ssl`, KMS-encrypted storage, backups and deletion protection.
* S3 blocks public access, allows TLS only, is versioned and KMS-encrypted. Task roles are limited to the `ws/*` prefix.
* ECR scans on push and uses immutable tags. CI runs pip-audit, npm audit, gitleaks and Trivy.

## 12. Verification summary

| Control | How verified in this build |
|---|---|
| Auth, CSRF, lockout, MFA, API keys, reset | API integration tests (live API + PostgreSQL) |
| Tenant isolation (HTTP and DB level) | API integration tests |
| RLS posture / roles | `migrate verify` |
| Sandbox limits | Unit tests + job pipeline test |
| Security headers / CSP | Browser acceptance test runs the app under the CSP |
| Config hardening (dev tools never on deployed URLs) | `tests/api/test_config_hardening.py` |
| WAF, IAM, KMS, network rules | **Not executed** (Terraform not run in the build environment) |
| Google OIDC, Stripe/Razorpay live flows | **Not tested** against the providers |

## 13. Known gaps

- MFA recovery codes and passkeys.
- Enterprise SSO (SAML/OIDC) and SCIM.
- Distributed rate limiting (Redis).
- Secret-key rotation tooling.
- A hardened execution tier for native code (see §6).
- Automated dependency update bot.
- A formal penetration test.
