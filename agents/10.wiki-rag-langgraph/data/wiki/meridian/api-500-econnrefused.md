---
title: "Meridian API returns 500 with ECONNREFUSED"
application: Meridian
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-11-15
sample: true
---

# Meridian API returns 500 with ECONNREFUSED

## Symptom

An API call returns HTTP 500 with a message such as `connect ECONNREFUSED 127.0.0.1:3002`.

The gateway couldn't connect to an internal service. When there is no response to pass on, the gateway always returns 500.

## Use the port to find the service

| Port | Service | What users see |
|---|---|---|
| 3001 | Auth | Nobody can sign in; reading still works |
| 3002 | Blog | Home page loads with no posts |
| 3003 | Media | Uploads fail and uploaded images are missing |

## Fix

1. Search the Space logs for the service name and its last error.
2. If supervisor shows `FATAL`, fix the cause before you restart. A restart alone won't help.
3. Restart the Space. One service can't be restarted from outside the container.

## Similar message: `timeout of 30000ms exceeded`

The service is running but took more than 30 seconds, which is the gateway's limit. Check for a slow database query before you restart.
