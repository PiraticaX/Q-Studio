---
slug: qubits-and-classical-bits
title: Qubits and classical bits
category: concepts
summary: Qubits hold quantum states; classical bits store measurement outcomes.
tags: basics
aliases: qubit, classical bit, clbit
keywords: qubit, clbit
related: measurement
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
A circuit has `num_qubits` qubits (q0, q1, …) and `num_clbits` classical bits (c0, c1, …). Gates act on qubits; a measurement writes one classical bit. Outcomes are bitstrings over the classical bits with bit 0 right-most.
