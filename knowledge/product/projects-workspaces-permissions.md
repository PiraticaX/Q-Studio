---
slug: projects-workspaces-permissions
title: Projects, workspaces, organisations and permissions
category: product
summary: How organisations, workspaces, projects and roles control who can see and do what.
tags: permissions, rbac, sharing
aliases: roles, project sharing, workspace members
keywords: owner, admin, viewer, researcher, developer, share
related: data-privacy-boundaries
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
An **organisation** contains **workspaces**; a workspace contains **projects**. Members have one of six roles: owner, admin, billing admin, researcher, developer, viewer.

- Viewers can read projects, files, circuits, experiments and results.
- Developers can also edit projects and run simulations.
- Researchers can additionally share projects, submit hardware jobs and manage provider connections.
- Admins and owners manage members and workspace settings; owners also manage billing.
- `budget.manage` (owner, admin, billing admin) controls hardware budgets and rate cards.

Projects can be shared with individual users. Tenant isolation is enforced by PostgreSQL row-level security in addition to application checks, so guessing another workspace's IDs returns "not found".
