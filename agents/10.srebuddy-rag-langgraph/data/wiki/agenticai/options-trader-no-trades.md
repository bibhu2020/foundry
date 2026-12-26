---
title: "Options trader is not opening trades"
application: AgenticAI Options
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-10-22
sample: true
---

# Options trader is not opening trades

No trades is often correct. Check the rules before you call it a fault.

## Rules that block a trade

| Rule | Value |
|---|---|
| Minimum score | 0.55 |
| Open positions at once | 5 |
| Largest position | 20% of the portfolio |
| Days to expiry | 14 to 28 |
| Delta | 0.15 to 0.40, target 0.30 |

With $5,000 of starting capital, the 20% rule allows only $1,000 per position. That excludes most high-priced shares.

## Schedule (New York time)

- Scan at 10:00
- Position check every 30 minutes
- End-of-day snapshot at 16:15
- Self-tuning at 08:00 on the 1st of the month

The scheduler runs **inside the app**. If the Space is asleep at 10:00, there is no scan that day.

## Checks

1. Search the log for `daily_scan error`.
2. `get_options_chain(...) failed` for every ticker: Yahoo Finance is limiting us. Wait.
3. No scan entry at all: the Space was asleep or restarted.
4. The rules changed recently: self-tuning may have moved the scoring weights.
