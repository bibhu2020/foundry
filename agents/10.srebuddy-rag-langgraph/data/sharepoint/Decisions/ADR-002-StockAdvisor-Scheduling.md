---
title: "ADR-002: StockAdvisor scheduling in the API"
application: StockAdvisor
doc_type: Decision
status: Accepted
last_reviewed: 2026-02-24
sample: true
---

# ADR-002: StockAdvisor scheduling in the API

## Context

The agents used GitHub's own schedule. Runs often started 10 to 40 minutes late, which matters when trades are planned for set times.

## Options

| Option | For | Against |
|---|---|---|
| GitHub schedule | Nothing to host | Late runs |
| Schedule in the API | On time | Space must be awake |
| Paid scheduler | Reliable | Cost and another system |

## Decision

The API starts the workflows at fixed UTC times. GitHub Actions still does the work.

## Results

- Runs start within a minute of the planned time.
- **If the Space is down, the run is missed and nothing retries it.**
- A keep-alive workflow became essential, not optional.
- Times move by one hour in New York when the clocks change, because they are fixed in UTC.

## Look at this again if

More than two trading days in a quarter miss a run.
