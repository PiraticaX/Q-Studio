---
slug: provider-ibm-quantum
title: IBM Quantum (partially supported, unverified)
category: providers
summary: Support status: adapter — implemented, verified with contract fixtures, not yet with a live account.
tags: provider, hardware, ibm
aliases: ibm, ibm quantum, can this circuit run on ibm
keywords: ibm_quantum, qiskit runtime, ibm
related: provider-connections, hardware-cost-notice
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Status: partially supported / unverified live.** Discovery, backend configuration and queue, calibration snapshots, status, result retrieval and cancellation use IBM's REST API. Submission uses qiskit-ibm-runtime (SamplerV2), which must be installed in the provider worker image; otherwise jobs fail with `sdk_missing` before anything is sent.

Requirements: IBM Cloud API key and service instance CRN; plan with hardware jobs; role with `job.hardware`. Dynamic circuits and synthetic noise are not accepted. Shots ≥ 1. Results are counts only (no state data). Your IBM account is billed by IBM.
