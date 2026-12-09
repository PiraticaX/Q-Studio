---
slug: algorithm-qml-classifier
title: Variational quantum classifier
category: algorithms
summary: Two-qubit hybrid classifier trained with parameter-shift gradients.
tags: algorithm, template
aliases: qml, quantum machine learning, classifier
keywords: qml_classifier, qml, quantum machine learning, classifier
related: comparing-runs, local-simulation
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Template id:** `qml_classifier` (Algorithm library).

Two-qubit hybrid classifier trained with parameter-shift gradients. Two-qubit model on a synthetic 2-D dataset; reports loss and accuracy curves and a confusion matrix.

**Inputs:** `dataset`, `samples`, `layers`, `epochs`, `learning_rate`, `seed`.

**Run locally:** Algorithms → Variational quantum classifier → set parameters → Run. Runs on the local statevector simulator and appears in the run list with its own experiment.

**Compare results:** run it twice (for example with and without noise in the Simulation lab, or with different parameters) and select both runs → Compare.

**Limitations:** educational demonstration at small simulator sizes.
