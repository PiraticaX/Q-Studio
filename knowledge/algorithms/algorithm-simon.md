---
slug: algorithm-simon
title: Simon's algorithm
category: algorithms
summary: Find the period s of a 2-to-1 function f(x) = f(x ⊕ s).
tags: algorithm, template
aliases: simon
keywords: simon, simon
related: comparing-runs, local-simulation
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Template id:** `simon` (Algorithm library).

Find the period s of a 2-to-1 function f(x) = f(x ⊕ s). Each run yields bitstrings y with y·s = 0; classical post-processing solves for s.

**Inputs:** `secret`.

**Run locally:** Algorithms → Simon's algorithm → set parameters → Run. Runs on the local statevector simulator and appears in the run list with its own experiment.

**Compare results:** run it twice (for example with and without noise in the Simulation lab, or with different parameters) and select both runs → Compare.

**Limitations:** educational demonstration at small simulator sizes.
