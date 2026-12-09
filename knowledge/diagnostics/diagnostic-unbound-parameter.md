---
slug: diagnostic-unbound-parameter
title: Unbound symbolic parameter (unbound_parameter)
category: diagnostics
summary: The circuit uses symbolic parameters without values. Simulation and hardware submission need numeric bindings.
tags: diagnostic, static-analysis
aliases: unbound parameter, unbound_parameter, unbound parameter
keywords: unbound_parameter, symbol, binding, theta
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The circuit uses symbolic parameters without values. Simulation and hardware submission need numeric bindings.

**Can Q-Studio convert it?** yes. **Can it run?** After binding values (parameter bindings).

**Supported alternatives:** Provide parameter_bindings when running.

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
