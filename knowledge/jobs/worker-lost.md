---
slug: worker-lost
title: Worker stopped responding (worker_lost)
category: jobs
summary: The worker processing the run stopped sending heartbeats, so the run was marked failed.
tags: jobs, errors
aliases: worker lost, worker_lost
keywords: worker_lost
related: job-statuses, job-timeline
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The worker processing the run stopped sending heartbeats, so the run was marked failed.

**Error codes:** `worker_lost`.

Open the run's **Provenance** tab to see the timeline events and the exact error code. Knowledge Copilot's *Diagnose this run* lists the evidence, what was not verified, and whether re-running is safe or could create a provider charge.
