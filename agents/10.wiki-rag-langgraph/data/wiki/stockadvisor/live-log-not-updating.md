---
title: "StockAdvisor live log is not updating"
application: StockAdvisor
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-08-14
sample: true
---

# StockAdvisor live log is not updating

The agent writes each log line to the database. The API reads the row every 500 ms and streams new text to the browser.

## Narrow it down

| Check | If yes | If no |
|---|---|---|
| Does the log grow after a page refresh? | Streaming problem: reopen the page, check for a proxy that buffers responses | Agent isn't writing: check the workflow |
| Is the GitHub job still installing dependencies? | Normal; the first line appears after about a minute | Continue |
| Do other pages load? | Continue | API or database problem |

## Browser shows 401 on the stream

The session expired during a long run. Sign in again. The agent isn't affected.

## Many open streams slow the API

Every open log page queries the database twice a second. Close unused tabs during an incident.
