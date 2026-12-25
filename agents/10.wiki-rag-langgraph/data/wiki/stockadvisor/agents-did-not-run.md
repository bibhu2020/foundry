---
title: "StockAdvisor agents did not run"
application: StockAdvisor
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-11-19
sample: true
---

# StockAdvisor agents did not run

## How scheduling works

The StockAdvisor **API** holds the schedule and starts a GitHub Actions workflow at each time. If the Space is asleep, restarting or down at that moment, **the run is missed and isn't retried**.

## Expected times (UTC, Monday to Friday)

| Agent | Time |
|---|---|
| Market analyst | 13:30 |
| Paper trader | 14:30, 17:00, 19:45 |
| Retrospective | Monday 04:00; does work only after the last Sunday of the month |

Times are fixed in UTC, so they move by one hour in New York time when the clocks change.

## Diagnose

1. **No workflow run in GitHub:** the API didn't trigger it.
   - Search the Space logs for `Scheduled dispatch failed`. See `github-dispatch-failed.md`.
   - No log line at all: the Space was down. Check the keep-alive workflow.
2. **Workflow is green but there is no report:** open the log and look for `Market is closed`. The agent exits successfully on weekends, NYSE holidays and outside trading hours.
3. **Workflow failed:** see `../general/github-actions-troubleshooting.md`.

## Recover

Follow `manual-agent-run-sop.md`. Run the market analyst before the paper trader, because the trader uses the analyst's picks.
