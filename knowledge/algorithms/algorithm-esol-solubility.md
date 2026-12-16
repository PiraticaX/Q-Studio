---
slug: algorithm-esol-solubility
title: ESOL water-solubility screening
category: algorithms
summary: Compare measured ESOL solubility with matched classical and quantum kernels.
tags: algorithm, benchmark
aliases: ESOL water-solubility screening
keywords: esol solubility
related: algorithm-quantum-kernel-classifier
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-16
---
The benchmark validates the imported data checksums, fits preprocessing on training molecules only, and splits by molecular family. Both models fit ridge regression on the same descriptors. Reports include held-out MAE and RMSE in log10(mol/L), per-molecule predictions and molecular structure links. No claim of drug efficacy or quantum advantage is made.
