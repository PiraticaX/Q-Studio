---
slug: shot-statistics
title: Shot-based statistics
category: concepts
summary: Counts estimate probabilities with sampling error.
tags: statistics
aliases: shots, sampling error, confidence interval
keywords: shots, wilson, confidence
related: result-interpretation, comparing-runs
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
With N shots, an outcome observed k times has frequency k/N. Its uncertainty shrinks roughly as 1/√N. Q-Studio shows 95% Wilson score intervals. Two runs of the same circuit with different seeds or on hardware will differ by sampling noise even when the underlying distribution is identical.
