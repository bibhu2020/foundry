---
title: "JobSearch auto-apply limits and 429 errors"
application: JobSearch
doc_type: Reference
status: Current
last_reviewed: 2026-11-14
sample: true
---

# JobSearch auto-apply limits and 429 errors

A 429 from auto-apply is normally a limit doing its job, not an outage.

| Limit | Default | Setting | Applies to |
|---|---|---|---|
| Runs started per 24 hours | 25 | `APPLY_USER_DAILY_LIMIT` | Each user |
| Unfinished runs | 10 | `APPLY_MAX_PENDING_RUNS` | All users together |
| LinkedIn Easy Apply per day | 40 | `EASY_APPLY_GLOBAL_DAILY_CAP` | All users together |
| Easy Apply per day | 5 | User's own setting, 0 to 5 | Each user |

## Which limit was it?

- "Daily limit reached (25 applications per 24 hours)": the user's own limit. The message says when the next one is available.
- "The apply service is busy": too many unfinished runs across all users.

## The service is busy but nobody is applying

Old runs may be stuck. A Space restart marks every unfinished run as failed and clears the count. Warn active users first.

## Don't raise the Easy Apply limit

All users share one IP address. A higher limit raises the risk that LinkedIn blocks everyone.
