---
slug: what-is-q-studio
title: What is Q-Studio?
category: product
summary: An integrated studio for writing, converting, simulating and tracking quantum programs, with optional hardware providers.
tags: overview
aliases: about q-studio, q-studio overview
keywords: studio, overview
related: knowledge-copilot-limitations, local-simulation, provider-connections
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Q-Studio lets you write quantum programs in Qiskit, Cirq, PennyLane or OpenQASM, see them as circuits, edit circuits visually, simulate them locally with or without synthetic noise, inspect simulator states, and track runs in an experiment registry.

Hardware providers (IBM Quantum, Amazon Braket) connect through adapters using your own provider account. Q-Studio is not the hardware billing authority: providers bill you directly.

Everything Q-Studio reports is labelled with where it came from: exact simulator values, sampled counts, provider-reported data, or static analysis of your code.
