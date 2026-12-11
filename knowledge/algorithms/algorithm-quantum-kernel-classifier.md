---
slug: algorithm-quantum-kernel-classifier
title: Quantum kernel classifier
category: algorithms
summary: Classify data with a two-qubit fidelity kernel.
tags: algorithm, qml, kernel
aliases: quantum kernel, kernel classifier
keywords: quantum kernel, fidelity kernel, qml
related: algorithm-qml-classifier
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-12
---
Q-Studio computes K(x,y)=|⟨φ(x)|φ(y)⟩|² from native statevectors, solves a regularised kernel ridge system, and reports train/test accuracy and the complete small kernel matrix.
