---
slug: diagnostic-export-condition-not-expressible
title: Classical condition not expressible in the export target (export_condition_not_expressible)
category: diagnostics
summary: The generated code omits or changes a classical condition because the target language cannot express it in that form.
tags: diagnostic, static-analysis
aliases: export condition not expressible, export_condition_not_expressible, condition not emitted
keywords: export_condition_not_expressible, condition, export
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The generated code omits or changes a classical condition because the target language cannot express it in that form.

**Can Q-Studio convert it?** partial. **Can it run?** The QSIR circuit still runs locally; the exported code differs.

**Supported alternatives:** Export to OpenQASM 3 or Qiskit, which support more condition forms.

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
