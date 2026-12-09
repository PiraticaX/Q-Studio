---
slug: terminal-measurements
title: Terminal and mid-circuit measurements
category: concepts
summary: Measurements at the end of a circuit versus measurements followed by further operations.
tags: measurement, dynamic
aliases: mid-circuit measurement, dynamic circuit
keywords: terminal, dynamic, feed-forward
related: measurement, diagnostic-dynamic-control-unsupported
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
A **terminal** measurement is the last operation on its qubit. A **mid-circuit** measurement is followed by more operations on that qubit, by reset, or by gates conditioned on the result; such circuits are *dynamic*. The local simulator supports dynamic circuits. The current hardware adapters accept only circuits whose measurements are terminal.
