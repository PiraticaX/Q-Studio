---
slug: provider-connections
title: Provider connections and credentials
category: product
summary: How provider credentials are stored and used.
tags: providers, credentials, security
aliases: provider credentials, connect ibm, connect braket
keywords: credential, api key, role, externalid, connection
related: provider-ibm-quantum, provider-amazon-braket, hardware-cost-notice
product_version: 1.1
status: verified
visibility: authenticated
updated: 2026-12-10
---
A workspace member with `provider.manage` connects a provider account under **Hardware & providers**. Secret fields (API keys, secret access keys) are encrypted with AES-256-GCM on the server, never returned to the browser, and never included in exports, logs or Knowledge Copilot answers.

Amazon Braket connections use an IAM role in your AWS account, assumed with an ExternalId unique to the connection. Revoking a connection deletes the encrypted secret; hardware jobs still being monitored then end as `unknown` (`credential_revoked`).
