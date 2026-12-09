---
slug: diagnostic-operation-kept-as-source
title: Operation kept as source only (operation_kept_as_source)
category: diagnostics
summary: The operation (for example qml.adjoint of a template, mcx with more than two controls, or a ctrl_state argument) is recognised but not converted; it is kept in the source only.
tags: diagnostic, static-analysis
aliases: operation kept as source, operation_kept_as_source, kept as source
keywords: operation_kept_as_source, mcx, adjoint, ctrl_state
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The operation (for example qml.adjoint of a template, mcx with more than two controls, or a ctrl_state argument) is recognised but not converted; it is kept in the source only.

**Can Q-Studio convert it?** no. **Can it run?** Only with Run natively.

**Supported alternatives:** Decompose into supported gates (CCX supports two controls).

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
