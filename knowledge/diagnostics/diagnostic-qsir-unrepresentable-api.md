---
slug: diagnostic-qsir-unrepresentable-api
title: Framework API not representable in QSIR (qsir_unrepresentable_api)
category: diagnostics
summary: The source calls a framework API (for example a QuantumCircuit or Circuit method, or a PennyLane template) that has no QSIR equivalent, so it was left out of the extracted circuit.
tags: diagnostic, static-analysis
aliases: qsir unrepresentable api, qsir_unrepresentable_api, unsupported qiskit api, unsupported api
keywords: qsir_unrepresentable_api, representable, qiskit, cirq, pennylane
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The source calls a framework API (for example a QuantumCircuit or Circuit method, or a PennyLane template) that has no QSIR equivalent, so it was left out of the extracted circuit.

**Can Q-Studio convert it?** no. **Can it run?** Only with Run natively, if the framework SDK is installed in the worker.

**Supported alternatives:** Express the operation with gates from the Q-Studio gate library; Use Run natively to execute the program unchanged.

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
