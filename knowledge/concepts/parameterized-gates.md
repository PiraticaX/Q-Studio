---
slug: parameterized-gates
title: Parameterized gates and symbols
category: concepts
summary: Rotation angles can be numbers or named symbols bound at run time.
tags: parameters
aliases: parameters, symbols, parameter binding
keywords: theta, symbol, binding
related: gate-rotations, diagnostic-unbound-parameter
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Gates such as RX, RY, RZ, P, U and controlled rotations take angles. An angle can be a number, an expression, or a symbol (for example `theta`). Symbols must be bound (parameter bindings) before simulation or hardware submission; unbound symbols are reported as a validation warning.
