---
slug: conversion-fidelity
title: Conversion fidelity labels
category: product
summary: What exact, equivalent, approximate, partial and unsupported mean.
tags: fidelity, conversion
aliases: partial fidelity, what does partial fidelity mean, fidelity label
keywords: exact, equivalent, approximate, partial, unsupported, fidelity
related: static-analysis, partial-conversion
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
| Label | Meaning |
|---|---|
| `exact` | Every construct was represented one-to-one |
| `equivalent` | Represented with a mathematically equivalent construct |
| `approximate` | Represented, but not exactly (details in warnings) |
| `partial` | Some constructs could not be represented; the circuit is missing parts of your program |
| `unsupported` | No usable circuit could be extracted |

A `partial` conversion is refused for execution unless you explicitly allow partial execution, because the circuit would not match your program.
