---
slug: algorithm-qft
title: Quantum Fourier transform
category: algorithms
summary: Apply the QFT to a computational basis state.
tags: algorithm, template
aliases: qft, fourier
keywords: qft, qft, fourier
related: comparing-runs, local-simulation
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Template id:** `qft` (Algorithm library).

Apply the QFT to a computational basis state. Optionally verifies by applying the inverse QFT. The QFT output is a uniform-magnitude state with phases; counts alone do not show the phases.

**Inputs:** `n`, `input`, `verify_inverse`.

**Run locally:** Algorithms → Quantum Fourier transform → set parameters → Run. Runs on the local statevector simulator and appears in the run list with its own experiment.

**Compare results:** run it twice (for example with and without noise in the Simulation lab, or with different parameters) and select both runs → Compare.

**Limitations:** educational demonstration at small simulator sizes.
