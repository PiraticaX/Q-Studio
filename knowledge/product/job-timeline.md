---
slug: job-timeline
title: Job timeline and events
category: product
summary: Every lifecycle change is recorded as a job event with time, status and message.
tags: jobs, events, timeline
aliases: status timeline, events, job events
keywords: timeline, event, provenance
related: job-statuses, reproducibility-metadata
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The **Provenance** tab of a run lists its lifecycle events in order. Common event types:

- `submitted` (queued), `provisioning`, `running`, `succeeded`, `failed`, `cancelled`, `timed_out`;
- `cancel_requested`;
- hardware: `backend_selected`, `estimate_created`, `budget_checked`, `budget_rejected`, `provider_submitted`, `submission_rejected`, `submission_unknown`, `provider_progress` (with the raw provider status), `result_collection_started`, `result_collected`, `result_retrieval_failed`, `collection_retry_requested`, `cancel_failed`.

Events are written by the API and the worker; they are the primary evidence Knowledge Copilot uses when it diagnoses a run.
