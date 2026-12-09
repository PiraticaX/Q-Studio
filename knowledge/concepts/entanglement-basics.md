---
slug: entanglement-basics
title: Entanglement basics
category: concepts
summary: Entanglement needs a multi-qubit operation acting on qubits in superposition.
tags: entanglement
aliases: entanglement, bell pattern
keywords: entangle, bell, concurrence
related: gate-cx, algorithm-bell
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Entanglement can only be created by operations acting on two or more qubits (for example CX, CZ, controlled rotations or interaction gates). A common pattern is H on a control qubit followed by CX: on |00⟩ it prepares the Bell state (|00⟩ + |11⟩)/√2.

For simulator runs Q-Studio computes entanglement entropy, concurrence, negativity and mutual information from the state. For hardware runs it cannot: correlated counts are consistent with entanglement but do not prove it.
