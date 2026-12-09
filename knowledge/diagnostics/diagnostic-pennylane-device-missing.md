---
slug: diagnostic-pennylane-device-missing
title: No PennyLane device declared (pennylane_device_missing)
category: diagnostics
summary: Wires were inferred from the operations because no qml.device was found.
tags: diagnostic, static-analysis
aliases: pennylane device missing, pennylane_device_missing, no device
keywords: pennylane_device_missing, device, wires
related: static-analysis, conversion-fidelity
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Wires were inferred from the operations because no qml.device was found.

**Can Q-Studio convert it?** yes. **Can it run?** Yes; check the inferred wire count.

**Supported alternatives:** Declare qml.device with wires.

Diagnostic codes are assigned by Q-Studio's deterministic classifier to the messages produced by its static analysis and code generators.
