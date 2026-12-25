---
title: "StockAdvisor report has no picks or missing prices"
application: StockAdvisor
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-09-22
sample: true
---

# StockAdvisor report has no picks or missing prices

## How prices are found

The market analyst tries three sources in order: Yahoo Finance, Stooq, then Google Finance. A stock with no price from any of them is skipped.

## Few or no picks

1. Open the run log and count the skipped tickers.
2. **Nearly all skipped:** the sources are blocking or rate-limiting GitHub's runners. Wait 30 minutes and re-run.
3. **Few candidates to begin with:** the trending sources (Yahoo, Finviz, Reddit) returned little. The limit is 20 candidates per run.
4. **Candidates look fine but there are no picks:** check the final LLM step for an error or an unreadable reply.

## The same wrong data on every re-run

Fundamentals, technicals and sentiment are cached for the calendar day in `data/cache/YYYY-MM-DD.json`. For a local run, delete today's file. GitHub runners start clean, so this affects local runs only.

## Prices differ from a broker

Free sources can be delayed. A small difference isn't an incident.
