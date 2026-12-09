# AWS deployment guide

This guide deploys Q-Studio to AWS with the Terraform in `infrastructure/terraform`. The target is ECS Fargate behind an Application Load Balancer, with RDS PostgreSQL 16, S3, Secrets Manager, KMS, WAF and CloudWatch.

> **Verification status.** The Terraform and Dockerfiles in this repository were written and statically cross-checked, but `terraform validate/plan/apply` and `docker build` were **not executed** in the build environment (no Terraform CLI or Docker daemon). Run §9–§14 against a **dev** account first and fix anything `terraform validate` reports before staging and production. CI runs `terraform fmt -check` and `validate` on every push.

**Placeholders.** Everything in `<angle brackets>` is a value you supply, such as `<account-id>`, `<region>` or `<domain>`. No real IDs, ARNs, endpoints or passwords appear in this guide. Commands use `ENV=dev`; repeat them with `staging` and `prod`.

---

## 1. What gets deployed

```
Internet ──HTTPS──▶ WAF ─▶ ALB (public subnets, ACM certificate, HTTP→HTTPS redirect)
                              ├── /api/*, /healthz, /readyz ─▶ ECS service "api"  (private subnets)
                              └── everything else           ─▶ ECS service "web"  (nginx, static SPA)
ECS service "worker" (private subnets, no inbound) ─ claims jobs from PostgreSQL, runs the sandbox
RDS PostgreSQL 16 (private subnets, not publicly accessible, TLS enforced, KMS-encrypted)
S3 bucket (objects: files, results, exports; versioned, KMS, TLS-only) · Secrets Manager · ECR
CloudWatch logs/alarms/dashboard · SNS alarm topic · VPC flow logs (staging/prod)
```

| Environment | AZs | NAT | RDS | API tasks | Worker tasks |
|---|---|---|---|---|---|
| dev | 2 | single | db.t4g.micro, single-AZ, 3-day backups | 1–2 | 1–2 |
| staging | 2 | single | db.t4g.small, single-AZ, 7-day backups, deletion protection | 1–3 | 1–3 |
| prod | 3 | one per AZ | db.m7g.large, **Multi-AZ**, 14-day backups, deletion protection | 2–8 | 2–10 |

## 2. Prerequisites

| Tool | Version | Check |
|---|---|---|
| AWS CLI | v2 | `aws --version` |
| Terraform | ≥ 1.6 (CI uses 1.9.8) | `terraform version` |
| Docker with buildx | 24+ | `docker buildx version` |
| git, jq | any | `jq --version` |

You also need:
- An AWS account.
- A registered domain with a **Route 53 public hosted zone**, or the ability to delegate a subdomain to one.
- An email address for alarms.

## 3. AWS account and deployer permissions

Use a dedicated deployment identity, not the root user. SSO or an assumed role with MFA is recommended. It needs permission to manage VPC, EC2 networking, ECS, ECR, ELBv2, RDS, S3, KMS, Secrets Manager, IAM roles and policies (scoped to the `qstudio-*` prefix), ACM, Route 53, WAFv2, CloudWatch, SNS and DynamoDB (for state locking).

```bash
aws configure sso --profile qstudio-<env>      # or: aws configure --profile qstudio-<env>
```

## 4. Shell setup

```bash
export AWS_PROFILE=qstudio-<env>
export AWS_REGION=<region>                      # e.g. ap-south-1
export ENV=dev                                  # dev | staging | prod
export ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
aws sts get-caller-identity                     # confirm you are in the intended account
```

## 5. Naming

Resources are named `qstudio-<env>-…`; the module input is `name = "qstudio-${env}"`. The ECS cluster is `qstudio-<env>`, and the services are `api`, `worker` and `web`. ECR repositories are `qstudio-<env>/api`, `/worker` and `/web`. Secrets are `qstudio-<env>/<secret-name>`.

## 6. Domain and DNS

Pick the host name users will open, for example `<studio.your-domain>`. Its parent zone must exist in Route 53:

```bash
aws route53 list-hosted-zones-by-name --dns-name <your-domain> --query 'HostedZones[0].[Id,Name]'
```

Terraform creates the ACM certificate, its DNS validation records and the alias record for the ALB in that zone.

## 7. Remote state (once per account)

```bash
cd infrastructure/terraform/bootstrap-state
terraform init
terraform apply -var="region=$AWS_REGION" -var="prefix=<org>-qstudio"
terraform output        # → state_bucket, lock_table
```

## 8. Environment configuration

```bash
cd ../envs/$ENV
cp backend.hcl.example backend.hcl            # bucket = <state_bucket>, dynamodb_table = <lock_table>, region
cp terraform.tfvars.example terraform.tfvars  # domain_name, hosted_zone_name, email_from, alarm_email, …
```

Both files are git-ignored. `terraform.tfvars` contains no secrets: every credential lives in Secrets Manager (§18–§19).

## 9. Initialise

```bash
terraform init -backend-config=backend.hcl
terraform validate
```

## 10. Review the plan

```bash
export IMAGE_TAG=$(git rev-parse --short=12 HEAD)
terraform plan -var-file=terraform.tfvars -var="image_tag=$IMAGE_TAG" -out=tfplan
```

Read the plan. On a first run it creates every resource; later plans must not show any replacement of the RDS instance on later runs.

## 11. Create the image repositories first

The ECS services reference images that must exist before tasks can start, so create ECR (and its KMS key) first:

```bash
terraform apply -var-file=terraform.tfvars -var="image_tag=$IMAGE_TAG" \
  -target='module.platform.aws_ecr_repository.this' -target='module.platform.aws_ecr_lifecycle_policy.this'
```

## 12. Build the images

From the repository root:

```bash
cd "$(git rev-parse --show-toplevel)"
REG=$ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com
docker buildx build --platform linux/amd64 -f infrastructure/docker/api.Dockerfile    -t $REG/qstudio-$ENV/api:$IMAGE_TAG    .
docker buildx build --platform linux/amd64 -f infrastructure/docker/worker.Dockerfile -t $REG/qstudio-$ENV/worker:$IMAGE_TAG .
docker buildx build --platform linux/amd64 -f infrastructure/docker/web.Dockerfile    -t $REG/qstudio-$ENV/web:$IMAGE_TAG    .
```

Task definitions declare `cpu_architecture = "X86_64"`, so build `linux/amd64`. To include the quantum SDKs in the worker for "run natively" and the IBM/Braket adapters, add `--build-arg WITH_FRAMEWORKS=1` to the worker build. The SDK pins in `apps/worker/requirements-frameworks.txt` are untested.

## 13. Push the images

```bash
aws ecr get-login-password | docker login --username AWS --password-stdin $REG
for s in api worker web; do docker push $REG/qstudio-$ENV/$s:$IMAGE_TAG; done
```

Repositories are immutable-tag. Every release needs a new tag; the git SHA works well.

## 14. Apply everything

```bash
cd infrastructure/terraform/envs/$ENV
terraform apply -var-file=terraform.tfvars -var="image_tag=$IMAGE_TAG"
terraform output
```

The services are created, but the API stays unhealthy until three things are done: the database is bootstrapped (§21), the database is migrated (§22), and email is configured (§27). That is expected. Every AWS environment runs in hardened mode (`QSTUDIO_ENV=staging`, or `production` for prod). In that mode the API refuses to start without SMTP settings, secure cookies and a real secret key. Development conveniences, such as the e-mail outbox endpoint, are never available on a deployed URL.

## 15. Network layout

* VPC `10.40.0.0/16` by default (`vpc_cidr`), with public subnets for the ALB and NAT and private subnets for ECS tasks and RDS.
* An S3 gateway endpoint keeps object traffic off the NAT.
* VPC flow logs go to CloudWatch in staging and prod.
* No task has a public IP. The only internet-facing component is the ALB.

## 16. Security groups

| Group | Inbound | Outbound |
|---|---|---|
| `qstudio-<env>-alb` | 80/443 from the internet | VPC CIDR only (targets: API :8000, web :8080) |
| `qstudio-<env>-api` | :8000 from ALB only | 443 (AWS APIs, OAuth, payments, AI), 587 (SMTP), 5432 to VPC |
| `qstudio-<env>-web` | :8080 from ALB only | 443 (ECR) |
| `qstudio-<env>-worker` | **none** | 443 (AWS, provider APIs), 5432 to VPC |
| `qstudio-<env>-db` | 5432 from API and worker groups only | none |

PostgreSQL and the workers are never reachable from the internet.

## 17. RDS PostgreSQL

* Instance `qstudio-<env>-db`, engine 16, gp3 storage with autoscaling, KMS-encrypted, `publicly_accessible = false`.
* Parameter group `qstudio-<env>-pg16` sets `rds.force_ssl = 1` and slow-query logging.
* The master user `qstudio_master` has a Terraform-generated password, stored in the `db-master` secret. The application never uses it.

## 18. Secrets created by Terraform

| Secret `qstudio-<env>/…` | Contents | Used by |
|---|---|---|
| `db-master` | master connection URL | `db-bootstrap` task only |
| `db-role-passwords` | JSON `{owner, app, worker}` (generated) | `db-bootstrap` task |
| `database-url-owner` | owner DSN (`sslmode=require`) | `migrate` task |
| `database-url-app` | app DSN | API |
| `database-url-worker` | worker DSN | worker |
| `secret-key` | 32 random bytes (session/CSRF signing, credential encryption key derivation) | API, worker |

These values also exist in Terraform state. Protect the state bucket: it is KMS-encrypted and versioned with public access blocked, and access should be restricted to deployers.

## 19. Secrets you fill in

Terraform creates `smtp` and `integrations` with empty values and ignores later changes, so set them with the CLI. Use files so values never land in shell history:

```bash
# SMTP (Amazon SES SMTP credentials, §27)
printf '{"username":"%s","password":"%s"}' '<ses-smtp-username>' '<ses-smtp-password>' > /tmp/smtp.json
aws secretsmanager put-secret-value --secret-id qstudio-$ENV/smtp --secret-string file:///tmp/smtp.json && shred -u /tmp/smtp.json

# Optional integrations — keep keys you don't use as ""
cat > /tmp/integrations.json <<'JSON'
{"GOOGLE_CLIENT_ID":"","GOOGLE_CLIENT_SECRET":"","ANTHROPIC_API_KEY":"",
 "STRIPE_SECRET_KEY":"","STRIPE_WEBHOOK_SECRET":"",
 "RAZORPAY_KEY_ID":"","RAZORPAY_KEY_SECRET":"","RAZORPAY_WEBHOOK_SECRET":""}
JSON
aws secretsmanager put-secret-value --secret-id qstudio-$ENV/integrations --secret-string file:///tmp/integrations.json && shred -u /tmp/integrations.json

# Tasks read secrets at start-up: restart to pick up changes
aws ecs update-service --cluster qstudio-$ENV --service api --force-new-deployment
```

Provider credentials (IBM Quantum, Braket) are **not** deployment secrets. Users enter them per workspace in the app, and they are encrypted with AES-256-GCM in the database (§31).

## 20. Encryption (KMS)

A customer-managed key `alias/qstudio-<env>` with rotation enabled encrypts RDS storage, Performance Insights, S3 objects, ECR images, Secrets Manager secrets and CloudWatch log groups. The execution role may decrypt secrets, and task roles may use the key for S3 only.

## 21. Bootstrap the database (once per environment)

This runs `python -m qstudio_api.db.bootstrap` inside the VPC. It creates the roles `qstudio_owner/app/worker` with the generated passwords, plus the `qstudio` database.

```bash
CLUSTER=$(terraform output -raw ecs_cluster)
SUBNETS=$(terraform output -json private_subnet_ids | jq -r 'join(",")')
SG=$(terraform output -raw api_security_group_id)
NET="awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$SG],assignPublicIp=DISABLED}"

TASK=$(aws ecs run-task --cluster $CLUSTER --launch-type FARGATE \
  --task-definition $(terraform output -raw db_bootstrap_task_definition) \
  --network-configuration "$NET" --query 'tasks[0].taskArn' --output text)
aws ecs wait tasks-stopped --cluster $CLUSTER --tasks $TASK
aws ecs describe-tasks --cluster $CLUSTER --tasks $TASK --query 'tasks[0].containers[0].exitCode'   # → 0
```

The task is idempotent, so re-running it resets the role passwords to the values in `db-role-passwords`.

## 22. Run migrations

Run this on first deployment and on every release that adds files under `database/migrations/`:

```bash
TASK=$(aws ecs run-task --cluster $CLUSTER --launch-type FARGATE \
  --task-definition $(terraform output -raw migrate_task_definition) \
  --network-configuration "$NET" --query 'tasks[0].taskArn' --output text)
aws ecs wait tasks-stopped --cluster $CLUSTER --tasks $TASK
aws ecs describe-tasks --cluster $CLUSTER --tasks $TASK --query 'tasks[0].containers[0].exitCode'   # → 0
```

## 23. Check the migration logs

```bash
aws logs tail /qstudio/qstudio-$ENV/migrate --since 30m
# expect: "N migration(s) applied; schema at version 7"
```

To run `migrate verify` (the RLS and role check), override the command:

```bash
aws ecs run-task --cluster $CLUSTER --launch-type FARGATE --network-configuration "$NET" \
  --task-definition $(terraform output -raw migrate_task_definition) \
  --overrides '{"containerOverrides":[{"name":"migrate","command":["python","-m","qstudio_api.db.migrate","verify"]}]}'
```

## 24. Services and health

```bash
aws ecs update-service --cluster $CLUSTER --service api --force-new-deployment
aws ecs wait services-stable --cluster $CLUSTER --services api worker web
curl -fsS https://<studio.your-domain>/healthz     # {"status":"ok"}
curl -fsS https://<studio.your-domain>/readyz      # checks the database
```

Deployments use the ECS deployment circuit breaker with automatic rollback.

## 25. Load balancer, TLS and DNS

* ACM issues the certificate for `domain_name` with DNS validation; `terraform apply` waits for it.
* The HTTPS listener uses policy `ELBSecurityPolicy-TLS13-1-2-2021-06`, and HTTP redirects to HTTPS.
* ALB access logs go to a private, encrypted S3 bucket.
* The API runs with `QSTUDIO_TRUST_PROXY=true` and `QSTUDIO_COOKIE_SECURE=true`.

## 26. Object storage

The bucket is `qstudio-<env>-objects-<account-id>` (`terraform output objects_bucket`). It is versioned and KMS-encrypted, with public access blocked, a TLS-only bucket policy and lifecycle rules. Keys are prefixed `ws/<workspace-id>/…`, and task roles can only touch `ws/*`.

## 27. Email (Amazon SES)

1. Verify the sending domain:
   ```bash
   aws sesv2 create-email-identity --email-identity <your-domain>
   ```
   Then add the DKIM CNAMEs it returns to Route 53.
2. Request production access (leave the SES sandbox) in the SES console.
3. Create SMTP credentials in SES → SMTP settings, and store them in `qstudio-<env>/smtp` (§19).
4. Set `smtp_host = "email-smtp.<region>.amazonaws.com"` and `email_from = "Q-Studio <no-reply@<your-domain>>"` in `terraform.tfvars`, then `terraform apply`. The API switches to `QSTUDIO_EMAIL_BACKEND=smtp` automatically when `smtp_host` is set.

Until this is done the API exits at start-up with `Configure QSTUDIO_EMAIL_BACKEND=smtp in production`. That is by design: without email delivery users could not verify their addresses or reset passwords. Do this step before §24.

## 28. Google sign-in (optional)

Configure these in the Google Cloud console:
- An OAuth consent screen.
- An OAuth client ID of type "Web application".
- Authorised redirect URI `https://<studio.your-domain>/api/v1/auth/oauth/google/callback`.

Put the ID and secret in the `integrations` secret (§19) and restart the API. Without these values the Google button is hidden.

## 29. Payments (optional)

1. Create products and prices (Stripe) or plans (Razorpay) for the paid plans.
2. Store `STRIPE_SECRET_KEY` and `STRIPE_WEBHOOK_SECRET`, or the Razorpay keys, in `integrations`.
3. Webhook endpoints:
   - `https://<studio.your-domain>/api/v1/billing/webhooks/stripe`
   - `https://<studio.your-domain>/api/v1/billing/webhooks/razorpay`

   Signatures are verified. Subscriptions become `active` only from a verified provider event, never from the browser.
4. Plan prices in `plans` are `NULL` until set by migration or by an administrator. Paid plans without prices are shown as "contact us".

## 30. Knowledge Copilot (no configuration)

From v1.1 the Copilot is the fully local Knowledge Copilot: it needs no AI provider, key or outbound network access. The API indexes `knowledge/` at start-up. `ANTHROPIC_API_KEY` (in `integrations`) and `QSTUDIO_COPILOT_MODEL` are no longer read; leave the key as `""` (the secret's JSON shape is kept so existing task definitions keep working) and remove it in a later infrastructure change.

## 31. Quantum providers

* **Local simulator.** It always works and needs nothing extra.
* **IBM Quantum.**
  1. Build the worker with `WITH_FRAMEWORKS=1`.
  2. Make sure outbound 443 from the worker is allowed (it is by default).
  3. Users add an IBM Cloud API key and service CRN under Workspace → Providers.
* **Amazon Braket.**
  1. Build the worker with `WITH_FRAMEWORKS=1` (includes boto3).
  2. Create an IAM role per customer account with Braket permissions and an S3 results bucket. Its trust policy must allow `terraform output worker_task_role_arn`.
  3. Add the role ARNs to `provider_assume_role_arns` in `terraform.tfvars` and re-apply.
  4. Users enter the role ARN, region and results bucket in the app.

Both adapters are **unverified against live accounts**. Hardware result retrieval is not implemented; see BUILD_STATUS.

## 32. Web application firewall

WAFv2 is attached to the ALB with:
- A per-IP rate rule (`waf_rate_limit`, default 2000 requests per 5 minutes).
- AWS managed rule groups: Common, KnownBadInputs and IP reputation.

Inspect blocked requests:

```bash
aws wafv2 list-web-acls --scope REGIONAL
aws wafv2 get-sampled-requests --web-acl-arn <web-acl-arn> --rule-metric-name rate-limit \
  --scope REGIONAL --time-window StartTime=<iso-start>,EndTime=<iso-end> --max-items 100
```

Full WAF request logging is not enabled by this Terraform. Add an `aws_wafv2_web_acl_logging_configuration` if your policy requires it.

## 33. Logs, metrics and alarms

* Log groups are `/qstudio/qstudio-<env>/{api,worker,web,migrate,db-bootstrap}`:
  ```bash
  aws logs tail /qstudio/qstudio-$ENV/api --follow
  ```
* Alarms go to the SNS topic `qstudio-<env>-alarms`; confirm the subscription email. They cover ALB 5xx, unhealthy API targets, API p95 latency, DB CPU, DB free storage and worker CPU.
* The CloudWatch dashboard `qstudio-<env>` shows requests, latency, errors, DB and ECS utilisation.
* Every API response carries `X-Request-Id`. Search for it in the API logs.

## 34. Scaling

API and worker services use target-tracking on CPU, at 60 % and 70 % respectively, between the desired and max counts in §1. The worker runs one sandbox at a time per task, so throughput scales with the worker task count. Raise `worker_max` for more concurrency, and `worker_cpu`/`worker_memory` and `sandbox_memory_mb` for bigger circuits.

## 35. Backups and recovery

* RDS automated backups with point-in-time restore, plus a final snapshot on deletion.
* Restore to a new instance:
  ```bash
  aws rds restore-db-instance-to-point-in-time --source-db-instance-identifier qstudio-$ENV-db \
    --target-db-instance-identifier qstudio-$ENV-db-restore --restore-time <iso-8601-utc>
  ```
  Then point the `database-url-*` secrets at the new endpoint, or rename the instances, and restart the services.
* S3 versioning allows object recovery. Test a restore at least once per quarter.

## 36. Releasing updates and rolling back

```bash
export IMAGE_TAG=$(git rev-parse --short=12 HEAD)
# build + push (§12–§13), then:
terraform -chdir=infrastructure/terraform/envs/$ENV apply -var-file=terraform.tfvars -var="image_tag=$IMAGE_TAG"
# if the release contains new migrations, run §22 BEFORE the new API tasks receive traffic
aws ecs wait services-stable --cluster qstudio-$ENV --services api worker web
```

To roll back, re-apply with the previous `image_tag`. Migrations are forward-only and must stay backward-compatible with the previous release: add columns and tables, and drop them only in a later release. Promote the same image tag through dev → staging → prod.

## 37. Cost and teardown

Main cost drivers:
- NAT gateways (one in dev and staging, three in prod).
- The RDS instance, plus Multi-AZ in prod.
- Fargate vCPU and memory hours.
- ALB and WAF, CloudWatch logs, Secrets Manager and KMS.

Estimate with the AWS Pricing Calculator for your region.

To tear down a non-production environment:

```bash
terraform -chdir=infrastructure/terraform/envs/$ENV destroy -var-file=terraform.tfvars -var="image_tag=$IMAGE_TAG"
```

For staging and prod, set `db_deletion_protection = false` first. The final RDS snapshot and the versioned buckets are retained or must be emptied manually.

## 38. Troubleshooting and go-live checklist

| Symptom | Likely cause |
|---|---|
| Tasks stop with `CannotPullContainerError` / `exec format error` | Image tag not pushed, or built for the wrong architecture (§12) |
| API unhealthy, logs show `password authentication failed` | §21 not run, or the role passwords changed; re-run the bootstrap task |
| API unhealthy, `relation … does not exist` | Migrations not applied (§22) |
| `no pg_hba.conf entry … SSL off` | The DSN lacks `sslmode=require` |
| API exits with `Configure QSTUDIO_EMAIL_BACKEND=smtp` | `smtp_host` not set in `terraform.tfvars` (§27) |
| Verification emails never arrive | SES identity not verified, still in the SES sandbox, or wrong SMTP credentials (§27) |
| 403 `csrf_failed` behind a proxy | Missing `X-CSRF-Token`, or the cookie was dropped because the site is not on HTTPS |
| Jobs stay `queued` | Worker service not running, or worker cannot reach RDS (check its security group) |

Go-live checklist:
- [ ] `terraform plan` is clean.
- [ ] `migrate verify` reports OK.
- [ ] `/readyz` is 200.
- [ ] Register, verify email and log in all work.
- [ ] A Bell job succeeds.
- [ ] Alarms subscription is confirmed.
- [ ] SES is out of the sandbox.
- [ ] `integrations` secret is reviewed.
- [ ] Backups are enabled and a test restore was performed.
- [ ] WAF is attached.
- [ ] DNS points to the ALB and the certificate is valid.
- [ ] Access to the Terraform state is restricted.
- [ ] The legal pages (terms and privacy) have been reviewed by counsel.
