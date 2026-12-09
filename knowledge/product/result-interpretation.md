---
slug: result-interpretation
title: Interpreting results
category: product
summary: How to read counts, probabilities and state views, and what they do not tell you.
tags: results, histogram
aliases: explain results, histogram, counts
keywords: counts, probabilities, wilson, histogram, bit order
related: shot-statistics, statevector-limitations, export-formats
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
- **Counts** are sampled outcomes. The histogram shows frequencies with 95% Wilson score intervals; small differences may be sampling noise.
- **Exact probabilities** appear only for simulator runs and come from the simulated state.
- **Bit order**: classical bit 0 is the right-most character of every bitstring.
- **State views** (Bloch spheres, Q-sphere, statevector, density matrix) exist only for simulator runs. Q-Studio never reconstructs a state from counts.
- **Hardware results** contain counts (or provider-reported probabilities) only, plus provider metadata.
