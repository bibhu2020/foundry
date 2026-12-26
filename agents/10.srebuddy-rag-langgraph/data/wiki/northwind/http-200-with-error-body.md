---
title: "Northwind returns 200 but the body is an error"
application: Northwind
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-11-16
sample: true
---

# Northwind returns 200 but the body is an error

## Symptom

The browser or a monitor sees HTTP 200, but the body says something like:

```json
{ "statusCode": 404, "message": "Order not found" }
```

## Cause

The gateway accepts any backend status up to 500 and passes on only the body. The original status code is lost. This is a known weakness in the gateway's Northwind module.

## Why it matters

- **Uptime checks that look only at the status code stay green while the API is failing.**
- The circuit breaker doesn't open for these errors.

## Diagnose

1. Read `statusCode` in the body. That is the real status.
2. Call the Northwind API directly to confirm:

```bash
kubectl port-forward deployment/northwindapi-nestjs 3002:3002 -n $NS
curl -i http://localhost:3002/api/<path>
```

3. Look in the Northwind API log, not the gateway log.

## Monitoring

Checks must test for an expected field in the body, not only the status.
