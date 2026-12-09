---
slug: static-analysis
title: Static analysis of source code
category: product
summary: How Q-Studio reads Qiskit, Cirq, PennyLane and OpenQASM without running your code.
tags: static-analysis, conversion, diagnostics
aliases: static analysis, code to circuit, conversion diagnostics
keywords: parse, ast, unsupported, diagnostic
related: conversion-fidelity, qsir-overview
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Code-to-circuit conversion parses your source statically: it never executes it. Only statically identifiable constructs (constructors, gate calls, static loops and constants, symbolic parameters) are converted.

Each conversion reports:

- a **fidelity label** (see *Conversion fidelity labels*);
- **unsupported constructs** with line numbers and a reason;
- **warnings** (for example multiple circuits found, or no framework detected);
- assumptions made during conversion.

Arbitrary Python can still be run with *Run natively* in the sandbox; Q-Studio then does not infer a circuit from it.
