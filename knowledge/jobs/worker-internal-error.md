---
slug: worker-internal-error
title: Worker internal error
category: jobs
summary: The worker hit an unexpected error before or after running your program; the run was marked failed (or unknown for hardware submissions in progress).
tags: jobs, errors
aliases: worker internal error, worker stopped, worker_internal_error, worker_stopped
keywords: worker_internal_error, worker_stopped
related: job-statuses, job-timeline
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The worker hit an unexpected error before or after running your program; the run was marked failed (or unknown for hardware submissions in progress).

**Error codes:** `worker_internal_error`, `worker_stopped`.

Open the run's **Provenance** tab to see the timeline events and the exact error code. Knowledge Copilot's *Diagnose this run* lists the evidence, what was not verified, and whether re-running is safe or could create a provider charge.
