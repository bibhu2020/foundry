---
title: "Meridian returns 502 Bad Gateway"
application: Meridian
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-11-15
sample: true
---

# Meridian returns 502 Bad Gateway

## What it means

nginx is running but can't reach the service behind it. The path tells you which one:

| Failing path | Service to check | Port |
|---|---|---|
| `/api/*` | API gateway | 3000 |
| `/uploads/*` | Media service | 3003 |

If `/` also fails, the problem is the Space itself, not a 502 from nginx. See `../general/restart-a-space-sop.md`.

## Diagnose

1. Open the Space logs and search for `gateway` or `media` with `exited` or `FATAL`. Supervisor writes these lines.
2. `exited` once, then `RUNNING`: the service crashed and recovered. Look at the lines just before the exit.
3. `FATAL Exited too quickly`: supervisor has stopped retrying. The service can't start, usually because of a missing secret or a database error.
4. Just after a deployment, wait two minutes. nginx can start before the gateway is ready, so short 502s are normal.

## Fix

- **Database error in the log:** follow `../general/database-connection-troubleshooting.md`.
- **Killed without an error:** likely out of memory. Speech generation uses the most. Restart, then see `narration-tts-slow.md`.
- **Started after a release:** roll back.

## Not a 502?

A 500 with `ECONNREFUSED` means the gateway is up but auth, blog or media is down. See `api-500-econnrefused.md`.
