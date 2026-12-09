---
slug: data-privacy-boundaries
title: Data and privacy boundaries
category: product
summary: What stays inside Q-Studio and what is never shared.
tags: privacy, security
aliases: privacy, data privacy, security
keywords: privacy, rls, tenant, external
related: knowledge-copilot-limitations, projects-workspaces-permissions
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
- Project files, circuits, results and experiment metadata are tenant data protected by row-level security.
- Knowledge Copilot is fully local: it uses version-controlled Q-Studio documentation and data you are allowed to see. It sends nothing to any external AI provider, search service or model.
- Hardware jobs send only the compiled program, shots and backend to the provider you chose, with your credentials.
- Provider secrets are encrypted and never returned to the browser.
