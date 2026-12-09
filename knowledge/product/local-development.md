---
slug: local-development
title: Local development
category: product
summary: Running Q-Studio locally without cloud credentials.
tags: development
aliases: local setup, development
keywords: local, setup, postgres
related: knowledge-copilot-limitations
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Q-Studio runs locally with PostgreSQL, the API and a worker; no cloud accounts, GPU or AI keys are needed. See DEVELOPMENT.md for setup and tests. Knowledge articles live in `knowledge/` and are indexed automatically when the API starts (or with `python -m qstudio_api.knowledge`).
