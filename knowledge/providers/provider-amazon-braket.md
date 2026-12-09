---
slug: provider-amazon-braket
title: Amazon Braket (partially supported, unverified)
category: providers
summary: Support status: adapter — implemented, verified with contract fixtures, not yet with a live account.
tags: provider, hardware, braket, aws
aliases: braket, aws braket, amazon braket
keywords: amazon_braket, braket, aws
related: provider-connections, hardware-cost-notice
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
**Status: partially supported / unverified live.** Device discovery and calibration (where devices publish standardized data), OpenQASM 3 task submission with idempotency, status with queue position, S3 result retrieval and cancellation via boto3.

Requirements: an IAM role in your AWS account trusting Q-Studio's worker with the connection's ExternalId, an `amazon-braket-` results bucket, boto3 in the provider worker image, a plan with hardware jobs and the `job.hardware` permission. Dynamic circuits and synthetic noise are not accepted. Your AWS account is billed by AWS.
