---
slug: algorithm-bernstein-vazirani
title: Bernstein–Vazirani
category: algorithms
summary: Recover a hidden bitstring s from f(x) = s·x with one query.
tags: algorithm, template
aliases: bernstein vazirani, hidden string
keywords: bernstein_vazirani, bernstein vazirani, hidden string
related: comparing-runs, local-simulation
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Template id:** `bernstein_vazirani` (Algorithm library).

Recover a hidden bitstring s from f(x) = s·x with one query. Ideal measurement of the input register returns s.

**Inputs:** `secret`.

**Run locally:** Algorithms → Bernstein–Vazirani → set parameters → Run. Runs on the local statevector simulator and appears in the run list with its own experiment.

**Compare results:** run it twice (for example with and without noise in the Simulation lab, or with different parameters) and select both runs → Compare.

**Limitations:** educational demonstration at small simulator sizes.
