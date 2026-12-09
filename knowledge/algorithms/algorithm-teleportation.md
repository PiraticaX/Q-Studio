---
slug: algorithm-teleportation
title: Quantum teleportation
category: algorithms
summary: Teleport a single-qubit state using a Bell pair, two classical bits and feed-forward.
tags: algorithm, template
aliases: teleportation
keywords: teleportation, teleportation
related: comparing-runs, local-simulation
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Template id:** `teleportation` (Algorithm library).

Teleport a single-qubit state using a Bell pair, two classical bits and feed-forward. Uses mid-circuit measurement and classically conditioned corrections, so it runs on the local simulator (dynamic circuit), not on the current hardware adapters.

**Inputs:** `theta`, `phi`.

**Run locally:** Algorithms → Quantum teleportation → set parameters → Run. Runs on the local statevector simulator and appears in the run list with its own experiment.

**Compare results:** run it twice (for example with and without noise in the Simulation lab, or with different parameters) and select both runs → Compare.

**Limitations:** educational demonstration at small simulator sizes.
