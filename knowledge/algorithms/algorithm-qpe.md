---
slug: algorithm-qpe
title: Quantum phase estimation
category: algorithms
summary: Estimate φ for U = P(2πφ) acting on its eigenstate |1⟩.
tags: algorithm, template
aliases: qpe, phase estimation
keywords: qpe, qpe, phase estimation
related: comparing-runs, local-simulation
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Template id:** `qpe` (Algorithm library).

Estimate φ for U = P(2πφ) acting on its eigenstate |1⟩. The counting register reads an n-bit approximation of φ.

**Inputs:** `counting_qubits`, `phase`.

**Run locally:** Algorithms → Quantum phase estimation → set parameters → Run. Runs on the local statevector simulator and appears in the run list with its own experiment.

**Compare results:** run it twice (for example with and without noise in the Simulation lab, or with different parameters) and select both runs → Compare.

**Limitations:** educational demonstration at small simulator sizes.
