---
slug: local-simulation
title: Local simulation
category: product
summary: Q-Studio's native statevector and density-matrix simulators.
tags: simulation, simulator
aliases: simulator, statevector simulator, run locally
keywords: statevector, density_matrix, seed, shots, local
related: noise-simulation, statevector-limitations, density-matrix-limitations
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The local simulator runs inside an isolated worker:

- **Statevector** — exact pure-state evolution, up to 24 qubits (plan limits may be lower). Memory grows as 2^n.
- **Density matrix** — mixed states with synthetic noise, up to 12 qubits (plan limits may be lower). Memory grows as 4^n.
- Mid-circuit measurement, reset and classically conditioned gates are supported.
- Shots are sampled with a seed; the same seed, circuit and settings give the same counts.

Exact probabilities and state views come from the simulator state; counts are samples.
