---
slug: reproducibility-metadata
title: Reproducibility metadata
category: product
summary: What Q-Studio records for every run so it can be reproduced and audited.
tags: provenance, reproducibility
aliases: provenance, run provenance, hashes
keywords: seed, hash, environment, provenance
related: job-timeline, experiment-registry
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
For every job Q-Studio stores, immutably once submitted:

- **source hash** (when the job came from code) and **circuit hash** (content hash of the QSIR circuit);
- shots, seed, backend, provider, noise model and parameter bindings;
- the code-to-circuit conversion report and fidelity label;
- the execution environment (engine and library versions) and isolation/resource data;
- the timeline of job events, and for hardware jobs the provider job id and raw provider status.

A database trigger prevents these provenance fields from being changed after submission, and stored results cannot be updated.
