---
title: "StockAdvisor run stuck in 'running'"
application: StockAdvisor
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-10-25
sample: true
---

# StockAdvisor run stuck in "running"

## Why it happens

An agent marks its own run as completed or failed when it finishes. If GitHub stops the job from outside, for example at the time limit, the agent can't update the row and it stays on `running`.

Time limits: market analyst and paper trader 30 minutes, retrospective 60 minutes.

## Fix

1. Find the workflow run in GitHub. If it is still active, **leave it alone**.
2. If the workflow has ended, list the stuck rows:

```sql
select id, agent_type, started_at
from agent_runs
where status = 'running' and started_at < now() - interval '2 hours';
```

3. Close them:

```sql
update agent_runs
set status = 'failed', finished_at = now(),
    error = 'Closed by SRE: workflow ended without updating the run'
where id = <id>;
```

4. For a paper trader run, check `positions` and `transactions` before you run it again. It may have traded before it stopped.

## Prevent

If runs often reach the limit, look for slow market data calls or a slow LLM provider.
