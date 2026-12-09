---
slug: hardware-cost-notice
title: Hardware cost notice, estimates and budgets
category: product
summary: Who bills you, how estimates are made and how budgets block submissions.
tags: cost, budget, hardware
aliases: hardware cost, budgets, rate cards, cost estimate
keywords: cost, budget, estimate, billing, charge, rate card
related: budget-errors, provider-connections
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Your provider bills you directly; Q-Studio is not the billing authority.

- **Estimates** come only from a figure the provider reports or from a rate card a workspace admin entered from the provider's published pricing (with a source link and effective date). Otherwise Q-Studio shows *No estimate available*.
- **Budgets** (workspace or project, monthly or all-time) are checked on the server before a hardware job is queued. A hard budget blocks the submission before anything reaches the provider.
- Re-running a hardware job creates a **new** provider job, which may be charged, and always requires explicit confirmation.
