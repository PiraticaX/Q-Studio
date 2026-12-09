---
slug: algorithm-vqe
title: Variational quantum eigensolver
category: algorithms
summary: Minimise ⟨H⟩ for the two-qubit H₂ Hamiltonian.
tags: algorithm, template
aliases: vqe, eigensolver
keywords: vqe, vqe, eigensolver
related: comparing-runs, local-simulation
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Template id:** `vqe` (Algorithm library).

Minimise ⟨H⟩ for the two-qubit H₂ Hamiltonian. Runs a classical optimiser over a parameterised ansatz on the simulator and reports the energy against the exact ground energy.

**Inputs:** `layers`, `max_iterations`, `seed`.

**Run locally:** Algorithms → Variational quantum eigensolver → set parameters → Run. Runs on the local statevector simulator and appears in the run list with its own experiment.

**Compare results:** run it twice (for example with and without noise in the Simulation lab, or with different parameters) and select both runs → Compare.

**Limitations:** educational demonstration at small simulator sizes.
