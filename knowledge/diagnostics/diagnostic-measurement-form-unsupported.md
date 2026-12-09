---
slug: diagnostic-measurement-form-unsupported
title: Measurement or observable form not supported (measurement_form_unsupported)
category: diagnostics
summary: The program measures in a way the converter does not extract (non-Pauli observables, mismatched measure() operands, or a reused measurement key).
tags: diagnostic, static-analysis
aliases: measurement form unsupported, measurement_form_unsupported, unsupported measurement, final measurement
keywords: measurement_form_unsupported, measure, observable, expval
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The program measures in a way the converter does not extract (non-Pauli observables, mismatched measure() operands, or a reused measurement key).

**Can Q-Studio convert it?** partial. **Can it run?** The rest of the circuit can run if partial execution is allowed; the measurement will differ from your program.

**Supported alternatives:** Use computational-basis measurements of individual qubits; Use Pauli-product expectation values.

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
