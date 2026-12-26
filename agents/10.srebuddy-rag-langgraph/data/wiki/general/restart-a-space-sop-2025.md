---
title: "Restart a Hugging Face Space (2025 version)"
application: All
doc_type: SOP
status: Deprecated
last_reviewed: 2025-04-02
sample: true
---

# Restart a Hugging Face Space (2025 version)

> **Deprecated.** Replaced by `restart-a-space-sop.md` in November 2026. Do not follow these steps. Kept for audit only.

## Old steps

1. Delete the Space from the Hugging Face settings page.
2. Create a new Space with the same name and the Docker SDK.
3. Re-run the deployment workflow.
4. Add the secrets again by hand.

## Why this was replaced

Deleting a Space removes its secrets. In one drill the secrets had to be collected again from several owners, which turned a five-minute restart into a two-hour outage.
