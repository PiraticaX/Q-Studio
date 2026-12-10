---
slug: knowledge-copilot-limitations
title: Knowledge Copilot: what it can and cannot do
category: product
summary: Knowledge Copilot answers only from verified Q-Studio knowledge and your authorised data.
tags: copilot, help
aliases: copilot, knowledge copilot, what can copilot do, ai
keywords: copilot, assistant, llm, ai
related: data-privacy-boundaries, what-is-q-studio
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Knowledge Copilot is a structured knowledge assistant, not a chatbot. It:

- explains selected circuits, gates, conversion diagnostics, runs, results and comparisons using stored data;
- searches Q-Studio documentation with PostgreSQL full-text search;
- recognises a fixed set of request types (explain, diagnose, compare, compatibility, templates, documentation).

The optional on-device suggested reading feature uses an already installed browser language model. Enable it under Settings → Privacy & data. It selects a verified article. The Q-Studio server composes the original answer. No external AI service receives the question.

Copilot is read-only. It cannot execute code, submit or retry jobs, or change settings, budgets or credentials. When it lacks verified information it says so.

Answers are assembled from templates and labelled with their evidence (QSIR, static analysis, job timeline, stored result, capability data, or documentation).
