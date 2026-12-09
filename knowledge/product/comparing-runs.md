---
slug: comparing-runs
title: Comparing runs
category: product
summary: How the comparison report classifies runs and when distances are valid.
tags: comparison, benchmark
aliases: compare runs, compare these runs, benchmark, tvd, hellinger
keywords: compare, tvd, hellinger, distance
related: experiment-registry, shot-statistics
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The comparison report classifies runs as local ideal simulation, local noisy simulation, provider simulator or raw hardware (GPU simulation and mitigated hardware are reserved for later releases and shown as *not included*).

Distances are reported only for pairs with the **same circuit hash** and the **same register width**:

- Total variation distance: TVD = ½ Σ |p − q| (0 = identical, 1 = disjoint);
- Hellinger fidelity: (Σ √(p q))²;
- Hellinger distance: √(1 − Σ √(p q)).

Distributions from counts include sampling error. Q-Studio never labels a run as a "winner".
