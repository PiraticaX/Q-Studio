---
slug: diagnostic-not-statically-evaluable
title: Value not statically evaluable (not_statically_evaluable)
category: diagnostics
summary: Static analysis needs values known without running the program. This expression, loop, name or call depends on runtime values, so it could not be evaluated.
tags: diagnostic, static-analysis
aliases: not statically evaluable, not_statically_evaluable, not statically evaluable, dynamic python
keywords: not_statically_evaluable, static, loop, range, expression
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Static analysis needs values known without running the program. This expression, loop, name or call depends on runtime values, so it could not be evaluated.

**Can Q-Studio convert it?** no. **Can it run?** Only with Run natively.

**Supported alternatives:** Use literal constants or simple arithmetic on constants; Use range() loops with literal bounds; Use symbolic parameters for angles.

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
