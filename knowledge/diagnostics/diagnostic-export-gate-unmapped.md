---
slug: diagnostic-export-gate-unmapped
title: Gate has no mapping in the export target (export_gate_unmapped)
category: diagnostics
summary: The target framework has no direct equivalent for this gate, so the generated code does not contain it as written.
tags: diagnostic, static-analysis
aliases: export gate unmapped, export_gate_unmapped, gate unmapped
keywords: export_gate_unmapped, mapping, export
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
The target framework has no direct equivalent for this gate, so the generated code does not contain it as written.

**Can Q-Studio convert it?** partial. **Can it run?** The QSIR circuit still runs locally.

**Supported alternatives:** Export to a target that supports the gate; Decompose the gate in the designer.

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
