---
slug: algorithm-deutsch-jozsa
title: Deutsch–Jozsa
category: algorithms
summary: Decide whether an oracle is constant or balanced with one query.
tags: algorithm, template
aliases: deutsch jozsa, oracle
keywords: deutsch_jozsa, deutsch jozsa, oracle
related: comparing-runs, local-simulation
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Template id:** `deutsch_jozsa` (Algorithm library).

Decide whether an oracle is constant or balanced with one query. All-zeros on the input register means constant; anything else means balanced.

**Inputs:** `n`, `oracle`, `mask`.

**Run locally:** Algorithms → Deutsch–Jozsa → set parameters → Run. Runs on the local statevector simulator and appears in the run list with its own experiment.

**Compare results:** run it twice (for example with and without noise in the Simulation lab, or with different parameters) and select both runs → Compare.

**Limitations:** educational demonstration at small simulator sizes.
