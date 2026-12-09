# Hardware providers guide (v1.1)

Q-Studio submits circuits to **your** provider accounts. Your provider bills you directly; Q-Studio
estimates are advisory and Q-Studio is never the billing authority for hardware.

| Provider | Support label | Discovery | Calibration | Submit | Status / queue | Results | Cancel | Idempotent submit |
|---|---|---|---|---|---|---|---|---|
| IBM Quantum (IBM Cloud) | `adapter` | REST | REST (`/backends/{id}/properties`) | qiskit-ibm-runtime SamplerV2 (needs SDK in worker) | REST | REST (`/jobs/{id}/results`) | REST | Q-Studio single-submit guard |
| Amazon Braket | `adapter` | boto3 | device capabilities (standardized) | boto3 `create_quantum_task` (OpenQASM 3) | boto3 incl. queue position | S3 `results.json` | boto3 | Braket `clientToken` = Q-Studio job id |

`adapter` means: implemented against the provider's published API and exercised with recorded-shape
contract fixtures (`tests/fixtures/providers/`), **not yet verified against a live account**. The
catalogue reports `verified_live: false` until someone runs a live smoke test.

## Lifecycle of a hardware job

```
queued → provisioning → compiling → submitted → running → collecting → succeeded
                                    (provider QUEUED is shown as submitted + raw status)
collecting ─ results cannot be retrieved ─→ unknown  (result_state = retrieval_failed)
unknown/retrieval_failed ─ "Retry result retrieval" ─→ collecting ─→ succeeded | unknown
```

* A job succeeds only after results are **retrieved, validated and stored** (`qstudio.result/1`).
  A provider "completed" state alone never produces success.
* The raw provider status is always kept (`raw_status`) and shown next to the Q-Studio status.
* Retrying retrieval only re-reads results; it never resubmits the circuit.
* Q-Studio never resubmits hardware jobs automatically. Re-running a hardware job creates a new job
  and requires a fresh explicit confirmation; budgets are checked again.
* If a worker stops after starting a submission but before the provider job id was stored, the job
  becomes `unknown` / `submission_state_unknown`: check the provider console. It is not resubmitted.

## IBM Quantum

1. Create an IBM Cloud API key and a Qiskit Runtime service instance; copy the instance CRN.
2. Hardware & providers → IBM Quantum → **Connect**: API key (secret, encrypted with AES-256-GCM),
   instance CRN, optional region (`us-east` default, or `eu-de`).
3. **Test** validates the key, **Backends → Refresh from provider** stores a device list snapshot.
   Per backend, **Details** stores configuration/queue and **Take snapshot** stores calibration
   (T1, T2, readout and gate errors exactly as reported, with the provider timestamp).
4. Submission needs `qiskit` and `qiskit-ibm-runtime` in the worker image
   (`apps/worker/requirements-providers.txt`); without them the job fails with `sdk_missing` before
   anything is sent. The REST API version header defaults to `2025-05-01`
   (`QSTUDIO_IBM_API_VERSION`).

## Amazon Braket

Tasks run in **your** AWS account through an IAM role that Q-Studio assumes with a per-connection
ExternalId (confused-deputy protection). Q-Studio refuses to use its own platform credentials unless
an operator sets `QSTUDIO_BRAKET_ALLOW_AMBIENT_CREDENTIALS=1` for a single-tenant installation.

1. Create a results bucket whose name starts with `amazon-braket-`.
2. Create the connection (role ARN, region, bucket, optional prefix). The connection row shows its
   ExternalId, `qstudio-<connection id>`.
3. Create the role with a trust policy for the principal that runs the Q-Studio worker, e.g.

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"AWS": "arn:aws:iam::<QSTUDIO_ACCOUNT>:role/<qstudio-worker-task-role>"},
    "Action": "sts:AssumeRole",
    "Condition": {"StringEquals": {"sts:ExternalId": "qstudio-<connection id>"}}
  }]
}
```

   and a permissions policy limited to `braket:SearchDevices`, `braket:GetDevice`,
   `braket:CreateQuantumTask`, `braket:GetQuantumTask`, `braket:CancelQuantumTask`, and
   `s3:PutObject`/`s3:GetObject` on the results bucket prefix.
4. Optionally store an access key pair (encrypted) used only to call `sts:AssumeRole`.

## Cost estimates and budgets

* Estimates come from a **provider-reported** figure (none of the current adapters expose one) or
  from a **rate card** an admin enters from the provider's published pricing, with an `https://`
  source and an effective date. Otherwise the UI says "No estimate available" and why.
* Time-based prices (per second) cannot be estimated without an expected duration; Q-Studio says so
  instead of guessing.
* Budgets (workspace or project, monthly or all-time, hard or warn-only) are evaluated on the server
  before a hardware job is queued, with the budget rows locked so concurrent submissions cannot
  both pass. A rejected submission is recorded as a `failed` job with `budget_exceeded`,
  `budget_estimate_unavailable` or `budget_currency_mismatch`, a `budget_rejected` timeline event
  and a `denied` audit entry. Nothing reaches the provider.
* Committed spend = sum of estimates of hardware jobs that reached (or may still reach) the
  provider. It is not your invoice.

## Comparison reports

`GET /api/v1/compare?jobs=…` and **Benchmarks** classify each run as local ideal simulation, local
noisy simulation, GPU simulation, provider simulator, hardware raw or hardware mitigated (GPU and
mitigation arrive with later milestones and are listed as "not included"). TVD, Hellinger fidelity and
Hellinger distance are reported only for pairs with the same circuit hash and register width.

## Live verification checklist (not done in this build)

1. Install `apps/worker/requirements-providers.txt` in the worker image.
2. With a low budget and a rate card in place, submit a 2-qubit Bell circuit with ≤100 shots to a
   provider simulator (Braket SV1) and then to one QPU.
3. Confirm counts, raw status, queue position, cancellation, and result retrieval; then set
   `verified_live=True` for the adapter in `qstudio_quantum/providers/__init__.py`.
