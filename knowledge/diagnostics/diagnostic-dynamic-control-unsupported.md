---
slug: diagnostic-dynamic-control-unsupported
title: Dynamic control flow not converted (dynamic_control_unsupported)
category: diagnostics
summary: The construct depends on runtime classical control (if_test blocks, conditions on measured values) that the static converter cannot represent in this form.
tags: diagnostic, static-analysis
aliases: dynamic control unsupported, dynamic_control_unsupported, dynamic control, if_test
keywords: dynamic_control_unsupported, if_test, dynamic, condition
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The construct depends on runtime classical control (if_test blocks, conditions on measured values) that the static converter cannot represent in this form.

**Can Q-Studio convert it?** partial. **Can it run?** The local simulator supports simple classically conditioned gates written in supported form; hardware adapters accept terminal measurements only.

**Supported alternatives:** Use single-level conditions on a classical register with a static integer value; Build the circuit in the visual designer with classical conditions.

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
