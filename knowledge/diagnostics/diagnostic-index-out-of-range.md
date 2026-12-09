---
slug: diagnostic-index-out-of-range
title: Qubit or classical-bit index out of range (index_out_of_range)
category: diagnostics
summary: An operation refers to a qubit, wire or classical bit that does not exist in the declared registers or device.
tags: diagnostic, static-analysis
aliases: index out of range, index_out_of_range, index out of range
keywords: index_out_of_range, index, range, wire
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
An operation refers to a qubit, wire or classical bit that does not exist in the declared registers or device.

**Can Q-Studio convert it?** no. **Can it run?** No — fix the index or the register size.

**Supported alternatives:** Declare larger registers; Use wires that exist on the qml.device.

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
