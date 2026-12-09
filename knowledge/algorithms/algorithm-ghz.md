---
slug: algorithm-ghz
title: GHZ state
category: algorithms
summary: n-qubit Greenberger–Horne–Zeilinger state.
tags: algorithm, template
aliases: ghz
keywords: ghz, ghz
related: comparing-runs, local-simulation
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Template id:** `ghz` (Algorithm library).

n-qubit Greenberger–Horne–Zeilinger state. H on q0 followed by a CX chain. Ideal results: all-zeros and all-ones with equal probability.

**Inputs:** `n`.

**Run locally:** Algorithms → GHZ state → set parameters → Run. Runs on the local statevector simulator and appears in the run list with its own experiment.

**Compare results:** run it twice (for example with and without noise in the Simulation lab, or with different parameters) and select both runs → Compare.

**Limitations:** educational demonstration at small simulator sizes.
