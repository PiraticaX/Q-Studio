---
slug: density-matrix-limitations
title: Density-matrix limitations
category: concepts
summary: Density matrices describe mixed states but cost 4^n memory.
tags: state, noise
aliases: density matrix
keywords: density, mixed
related: statevector-limitations, noise-simulation
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The density-matrix simulator represents mixed states (needed for noise). Memory grows as 4^n, so it is limited to small circuits (12 qubits at most). For hardware runs no density matrix is available.
