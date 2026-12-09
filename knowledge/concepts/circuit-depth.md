---
slug: circuit-depth
title: Circuit depth
category: concepts
summary: The number of layers of operations on the longest path.
tags: metrics
aliases: depth
keywords: depth, layers
related: circuit-size
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Depth counts layers: operations on disjoint qubits share a layer; an operation starts after every operation on its qubits (and on the classical bits it reads or writes). Barriers align qubits but do not add a layer. Deeper circuits take longer and accumulate more error on hardware.
