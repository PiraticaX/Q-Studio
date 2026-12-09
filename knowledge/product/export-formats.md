---
slug: export-formats
title: Export formats
category: product
summary: Which result, circuit and project exports exist and what each contains.
tags: export
aliases: export help, download results, how do i export
keywords: csv, json, pdf, zip, qasm, export, download
related: project-import-export, reports
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Run results** (run page → Export): full result JSON (with job and provenance), counts CSV, statevector CSV (simulator only), scientific PDF report, and the execution log.

**Circuits**: Qiskit, Cirq, PennyLane, OpenQASM 2, OpenQASM 3, QSIR JSON, and SVG/PNG/PDF diagrams. Generated code carries a fidelity label and warnings when a construct has no mapping in the target.

**Projects**: a ZIP archive with files, circuits, experiments and results metadata. Exports require the `export` permission.
