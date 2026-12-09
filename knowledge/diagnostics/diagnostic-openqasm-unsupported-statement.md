---
slug: diagnostic-openqasm-unsupported-statement
title: OpenQASM statement outside the supported subset (openqasm_unsupported_statement)
category: diagnostics
summary: The OpenQASM statement is malformed or uses a feature outside the subset Q-Studio parses.
tags: diagnostic, static-analysis
aliases: openqasm unsupported statement, openqasm_unsupported_statement, malformed openqasm, why is this openqasm unsupported, openqasm unsupported
keywords: openqasm_unsupported_statement, openqasm, qasm, statement
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The OpenQASM statement is malformed or uses a feature outside the subset Q-Studio parses.

**Can Q-Studio convert it?** partial. **Can it run?** The remaining statements can run if partial execution is allowed.

**Supported alternatives:** Use standard gate calls, qubit/bit declarations, measure, reset, barrier and simple if statements.

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
