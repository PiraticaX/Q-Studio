---
slug: diagnostic-export-qasm2-symbols
title: OpenQASM 2 cannot hold free parameters (export_qasm2_symbols)
category: diagnostics
summary: OpenQASM 2 has no free parameters, so symbols were substituted as described in the warning.
tags: diagnostic, static-analysis
aliases: export qasm2 symbols, export_qasm2_symbols, qasm2 parameters
keywords: export_qasm2_symbols, qasm2, symbol
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
OpenQASM 2 has no free parameters, so symbols were substituted as described in the warning.

**Can Q-Studio convert it?** partial. **Can it run?** Yes, with the substituted values.

**Supported alternatives:** Export to OpenQASM 3, which supports input parameters.

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
