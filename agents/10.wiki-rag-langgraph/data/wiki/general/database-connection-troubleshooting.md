---
title: "Database connection troubleshooting (Neon)"
application: All
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-11-05
sample: true
---

# Database connection troubleshooting (Neon)

Meridian, StockAdvisor, JobSearch, Northwind and the Options trader use PostgreSQL through `DATABASE_URL`. Most of them use Neon.

## Symptoms and causes

| Message | Likely cause | Fix |
|---|---|---|
| `password authentication failed` | Password rotated in one place only | Update every location, see `rotate-secrets-sop.pdf` |
| `too many connections` | Workflow runs and the API together exceed the limit | Use the pooled connection string; stop overlapping runs |
| `Connection terminated unexpectedly` | Database was suspended or restarted | Retry; the first query after idle is slow |
| `invalid connection option "channel_binding"` | Driver doesn't support that parameter | Remove `channel_binding` from the URL |
| `getaddrinfo ENOTFOUND` | Wrong host in the URL | Copy the host again from the Neon console |

## First check

```bash
psql "$DATABASE_URL" -c "select now();"
```

If this works from your machine but the app fails, the app has a different `DATABASE_URL`.

## Silent fallback to SQLite

Meridian and StockAdvisor use a local SQLite file when `DATABASE_URL` is missing. The app starts and looks healthy, but shows **old or empty data**, and anything saved is lost at the next restart. If users say their data has vanished, check that `DATABASE_URL` is set before anything else.
