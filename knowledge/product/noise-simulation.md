---
slug: noise-simulation
title: Noise simulation
category: product
summary: Synthetic noise channels available on the density-matrix simulator.
tags: noise, simulation
aliases: noisy simulation, noise model, ideal vs noisy
keywords: depolarizing, depolarising, damping, readout, noise
related: local-simulation, comparing-runs
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Gate noise requires the density-matrix simulator. Available channels: depolarising, bit flip, phase flip, amplitude damping, phase damping, and readout error.

These channels are **synthetic**: they are not calibrated to any real device. Use them to study sensitivity, not to predict hardware results. The simulation lab's *ideal vs noisy* mode runs both versions of a circuit and opens the comparison report.
