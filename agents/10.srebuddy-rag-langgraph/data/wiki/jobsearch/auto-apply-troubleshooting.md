---
title: "JobSearch auto-apply troubleshooting"
application: JobSearch
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-11-14
sample: true
---

# JobSearch auto-apply troubleshooting

Auto-apply fills in a job application in a real browser inside the container. See `apply-run-states.png` for the states.

## By message

| Message | Meaning | Action |
|---|---|---|
| Interrupted by restart | The Space restarted during the run | Start it again |
| Run lost (service restarted) | Only the agent service restarted | Start again; if it repeats, check memory |
| Apply agent is unavailable | Agent service is down | See `space-wont-start.md` |
| Only Wishlist jobs can be auto-applied | Card is in another column | Move the card to Wishlist |
| This job has no posting URL to apply on | Job was added as text | Add the URL |

## Run stays in "queued"

Two browsers can run at once (`APPLY_MAX_CONCURRENCY`, default 2). The third waits. Raising the limit needs more memory, so don't raise it during an incident.

## Run stays in "needs_input"

It is waiting for the user, often for an emailed code. If Gmail isn't connected, the user types the code in.

## Was the application really sent?

Trust only the state `submitted`. For anything else after `submitting`, ask the user to check their email for a confirmation **before** they retry. A retry can send a second application to the employer.
