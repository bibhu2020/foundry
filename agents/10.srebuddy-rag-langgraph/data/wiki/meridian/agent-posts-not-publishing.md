---
title: "Meridian agents are not publishing"
application: Meridian
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-11-11
sample: true
---

# Meridian agents are not publishing

## Schedules (UTC)

| Agent | When | Time limit |
|---|---|---|
| News | Daily at 06:00 and 18:00 | 15 min |
| Post | Sun, Tue, Thu, Sat at 03:00 | 30 min |
| Story | Mon, Wed, Fri, Sat at 04:00 | 45 min |
| Maintenance | 1st of the month at 00:00 | 90 min |
| Rebranding | First **Monday** of the month at 03:00 | 30 min |

The rebranding workflow's comments say Sunday, but its schedule is Monday. A run on Monday is correct behaviour.

## Checks

1. **Did the workflow run?** Look at the repository's Actions tab.
2. **Is a post waiting for approval?** The post agent creates a pending post. It isn't public until someone approves it.
3. **Is the Space awake?** Agents call the live site. If it is asleep, the first call can time out. Open the site, then re-run.
4. **401 from `/api/mcp`:** the key in GitHub and the key in the Space differ.
5. **LLM error:** see `../general/llm-provider-outage.md`.

## Approved but still not visible

The approval starts a separate workflow, "Post Agent Resume". If it failed, re-run it.
