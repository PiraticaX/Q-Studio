---
slug: qsir-overview
title: QSIR overview
category: product
summary: Q-Studio's framework-neutral circuit representation.
tags: qsir, circuits
aliases: qsir, intermediate representation
keywords: qsir, json, hash
related: static-analysis, circuit-depth, circuit-size
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
QSIR (Q-Studio Intermediate Representation) is a JSON circuit format: number of qubits and classical bits, registers, parameters and an ordered list of operations (gate, qubits, classical bits, parameters, optional classical condition).

Every circuit is validated (gate arity, index ranges, condition values) and content-hashed. The circuit hash is the identity used for provenance and for deciding whether two runs are comparable. QSIR is converted to and from Qiskit, Cirq, PennyLane and OpenQASM 2/3.
