---
slug: diagnostic-openqasm-no-qreg
title: No quantum register declared (openqasm_no_qreg)
category: diagnostics
summary: The OpenQASM program declares no qubits, so no circuit exists.
tags: diagnostic, static-analysis
aliases: openqasm no qreg, openqasm_no_qreg, no qreg
keywords: openqasm_no_qreg, qreg, qubit
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The OpenQASM program declares no qubits, so no circuit exists.

**Can Q-Studio convert it?** no. **Can it run?** No.

**Supported alternatives:** Declare qreg q[n]; (OpenQASM 2) or qubit[n] q; (OpenQASM 3).

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
