---
slug: statevector-limitations
title: Statevector limitations
category: concepts
summary: When a statevector exists and when it does not.
tags: state
aliases: statevector, no statevector
keywords: statevector, amplitude
related: density-matrix-limitations, result-interpretation
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
A statevector exists only for simulator runs of pure states. It is unavailable for hardware runs, for noisy (mixed) simulations, and for dynamic circuits after mid-circuit measurement (no single final state). Memory grows as 2^n (16 bytes per amplitude). Q-Studio never infers a statevector from counts.
