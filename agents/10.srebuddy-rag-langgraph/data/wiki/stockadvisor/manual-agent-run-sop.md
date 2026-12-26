---
title: "Run a StockAdvisor agent by hand"
application: StockAdvisor
doc_type: SOP
status: Current
last_reviewed: 2026-11-19
sample: true
---

# Run a StockAdvisor agent by hand

Use this after a missed or failed run.

## Before you start

1. Confirm that no run of the same agent is active.
2. **Paper trader only:** check that today's trades haven't already been made. The workflow queues a second run instead of blocking it, so both will trade.

## Option 1: Admin page

Sign in as an administrator, open **Admin**, choose the agent and trigger it.

## Option 2: GitHub CLI

```bash
gh workflow run market_analyst.yml -R bibhu2020/stockadvisor -f force=true -f triggered_by=manual
gh workflow run paper_trader.yml   -R bibhu2020/stockadvisor -f force=false -f triggered_by=manual
```

## Order

Market analyst first. Wait for it to complete, then start the paper trader.

## What `force` does

- `force=true` ignores trading **hours**.
- It does **not** ignore weekends or NYSE holidays. The agent exits without doing anything on those days.
- Leave it `false` for the paper trader, so that it doesn't trade on stale prices.

## Verify

The run shows `completed`, and a new report or transaction appears in the dashboard.
