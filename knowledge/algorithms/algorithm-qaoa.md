---
slug: algorithm-qaoa
title: QAOA for Max-Cut
category: algorithms
summary: Approximate Max-Cut on a small graph.
tags: algorithm, template
aliases: qaoa, max-cut, maxcut
keywords: qaoa, qaoa, max-cut, maxcut
related: comparing-runs, local-simulation
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Template id:** `qaoa` (Algorithm library).

Approximate Max-Cut on a small graph. Reports the expected cut, the best sampled cut and the approximation ratio against the exact maximum cut.

**Inputs:** `nodes`, `edges`, `layers`, `max_iterations`, `shots`, `seed`.

**Run locally:** Algorithms → QAOA for Max-Cut → set parameters → Run. Runs on the local statevector simulator and appears in the run list with its own experiment.

**Compare results:** run it twice (for example with and without noise in the Simulation lab, or with different parameters) and select both runs → Compare.

**Limitations:** educational demonstration at small simulator sizes.
