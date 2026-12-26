---
title: "GitHub Actions troubleshooting"
application: All
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-11-09
sample: true
---

# GitHub Actions troubleshooting

Scheduled agents, deployments and keep-alive pings all run in GitHub Actions.

## Workflow didn't start

1. Check **githubstatus.com**. Scheduled runs are often delayed at busy times.
2. Check that the workflow isn't disabled. GitHub disables schedules in public repositories after 60 days without repository activity.
3. StockAdvisor's agents are **not** on a GitHub schedule. The StockAdvisor API triggers them. See `../stockadvisor/agents-did-not-run.md`.

## Workflow started but failed

```bash
gh run list -R bibhu2020/<repo> --limit 10
gh run view <run-id> -R bibhu2020/<repo> --log-failed
```

| Log message | Meaning |
|---|---|
| `Bad credentials` | Token expired or revoked |
| `Resource not accessible by integration` | Token lacks a permission, often `actions: write` or `contents: write` |
| `The job running on runner ... has exceeded the maximum execution time` | Hit `timeout-minutes` |
| `Push rejected` | Another commit landed first |

## Safe to re-run?

- News digest, keep-alive and deployments: yes.
- StockAdvisor paper trader: **check first**. A second run can open new positions.
- Meridian post agent: check for a pending post first, or you may create a duplicate.
