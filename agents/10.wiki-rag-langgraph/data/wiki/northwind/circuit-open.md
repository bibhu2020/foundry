---
title: "Northwind 'Circuit is OPEN'"
application: Northwind
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-11-16
sample: true
---

# Northwind "Circuit is OPEN"

## What it means

The gateway stopped calling a backend after repeated failures. Callers get HTTP 500 "Failed to reach service". The gateway log shows `Circuit is OPEN`.

## Settings for the Northwind API breaker

| Setting | Value |
|---|---|
| Opens after | 3 failures in a row |
| Waits before trying again | 5 seconds |
| Closes after | 2 successes |

See `circuit-breaker-states.png`. The weather breaker has different settings: `weather-api-timeouts.md`.

## Fix the backend, not the breaker

1. Look in the gateway log **above** the first `Circuit is OPEN` line for the original error.
2. `ECONNREFUSED`: the backend is down. Check its pod.
3. `ENOTFOUND`: wrong service address. See `gateway-routing.md`.
4. 502, 503 or 504: the backend's ingress is up but the backend isn't ready.

When the backend recovers, the breaker closes by itself within seconds. There is no need to restart the gateway.

## What doesn't open the breaker

Responses with status 500 or lower are treated as successful calls. A backend that returns 500 for every request **never opens the breaker**. See `http-200-with-error-body.md`.
