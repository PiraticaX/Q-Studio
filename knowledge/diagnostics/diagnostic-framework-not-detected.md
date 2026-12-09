---
slug: diagnostic-framework-not-detected
title: No supported framework detected (framework_not_detected)
category: diagnostics
summary: The source does not import Qiskit, Cirq or PennyLane and is not OpenQASM.
tags: diagnostic, static-analysis
aliases: framework not detected, framework_not_detected, framework not detected
keywords: framework_not_detected, framework, import
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The source does not import Qiskit, Cirq or PennyLane and is not OpenQASM.

**Can Q-Studio convert it?** no. **Can it run?** Run natively executes it as plain Python.

**Supported alternatives:** Select the framework explicitly.

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
