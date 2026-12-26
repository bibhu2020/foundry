---
title: "StockAdvisor 'GitHub dispatch failed'"
application: StockAdvisor
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-10-25
sample: true
---

# StockAdvisor "GitHub dispatch failed"

The API starts agents through the GitHub API. This page covers failures at that step, both scheduled and from the Admin page.

| Message | Cause | Fix |
|---|---|---|
| `GITHUB_TOKEN not configured on the server` | Secret missing from the Space | Add it to the Space secrets, restart |
| `GitHub dispatch failed (401` | Token expired or revoked | Rotate the token |
| `GitHub dispatch failed (403` | Token lacks `actions: write`, or rate limited | Fix the token's permissions |
| `GitHub dispatch failed (404` | Wrong `GITHUB_REPO`, or token can't see the repository | Use `bibhu2020/stockadvisor` |
| `GitHub dispatch failed (422` | Workflow inputs changed | Compare the inputs with the workflow file |

## The secret has two names

- In the **Space**, it is `GITHUB_TOKEN`.
- In **GitHub Actions**, it is `GH_TOKEN`.

Rotate both. If only GitHub is updated, agents can still save PDFs but the API can't start them.

## After the fix

Missed runs aren't replayed. Start them by hand with `manual-agent-run-sop.md`.
