---
title: "ADR-001: PostgreSQL on Neon"
application: All
doc_type: Decision
status: Accepted
last_reviewed: 2025-08-12
sample: true
---

# ADR-001: PostgreSQL on Neon

## Context

Meridian, StockAdvisor and JobSearch run on Hugging Face Spaces, where local files are lost at restart. SQLite files saved in Git lost data and caused conflicts.

## Decision

Use Neon PostgreSQL for all production data. Keep SQLite for local development only.

## Results

- Data survives restarts and rebuilds.
- Agents in GitHub Actions and the web apps can share a database.
- Neon branches give a quick copy before a migration.
- The first query after an idle period is slower.
- **Risk:** Meridian and StockAdvisor fall back to SQLite without warning when `DATABASE_URL` is missing. The app looks healthy but shows the wrong data.

## Follow-up

Make production refuse to start without `DATABASE_URL`. JobSearch already does this. Meridian and StockAdvisor don't yet.
