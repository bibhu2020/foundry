---
title: "Northwind weather API timeouts"
application: Northwind
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-09-18
sample: true
---

# Northwind weather API timeouts

The gateway calls the weather API over gRPC on port 3022. The weather API calls an outside provider.

## Breaker settings

| Setting | Value |
|---|---|
| Timeout per call | 5 seconds |
| Opens when | 50% of calls fail |
| Waits before trying again | 10 seconds |

Current weather and forecast have separate breakers, so one can fail while the other works.

## Log lines

- `GetCurrentWeather breaker opened`
- `GetForecast breaker opened`

## Diagnose

1. **All calls fail at once:** check `WEATHER_SERVICE_API_KEY` and the provider's daily limit.
2. **Slow, then failing:** the outside provider is slow. Wait for it.
3. **`14 UNAVAILABLE`:** the gateway can't reach the weather API. Check that it is running and that port 3022 is open.

An HTTP health check on port 3022 always fails, because the service only speaks gRPC. Severity is SEV4: orders and customers aren't affected.
