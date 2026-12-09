---
slug: quotas-and-plans
title: Quotas and plans
category: product
summary: Plan limits that can reject a job before it runs.
tags: plans, quota, billing
aliases: quota, plan limit, limits
keywords: plan, quota, limit, concurrent
related: quota-errors
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
Each organisation has a plan with limits: daily jobs, concurrent jobs, maximum shots, statevector and density-matrix qubit limits, job timeout, projects, storage and whether hardware jobs are included. When a submission exceeds a limit the API returns `plan_limit`, `quota_exceeded` or `concurrency_limit` and nothing runs.
