---
slug: job-statuses
title: Jobs and execution statuses
category: product
summary: The meaning of every Q-Studio job status.
tags: jobs, status, lifecycle
aliases: job status, run status, statuses, lifecycle
keywords: queued, running, succeeded, failed, cancelled, timed_out, unknown, collecting, submitted
related: job-timeline, result-retrieval-failed
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
| Status | Meaning |
|---|---|
| `queued` | Waiting for a Q-Studio worker |
| `provisioning` | A worker claimed the job |
| `compiling` | Preparing the program (for hardware: preparing the submission) |
| `submitted` | Accepted by an external provider; the provider may still be queueing it |
| `running` | Executing |
| `collecting` | Results are being retrieved and validated |
| `succeeded` | Results were stored |
| `failed` | The run ended with an error; see the error code |
| `cancelled` | Cancelled by the user (or the provider) |
| `timed_out` | Exceeded the CPU or wall-clock limit |
| `unknown` | Q-Studio cannot confirm the outcome (for example the provider result could not be retrieved) |

Hardware jobs only reach `succeeded` after results are retrieved and validated. `result_state` (`none`, `pending`, `collected`, `retrieval_failed`) shows the retrieval step separately.
