---
title: "Incident response SOP"
application: All
doc_type: SOP
status: Current
last_reviewed: 2026-11-10
sample: true
---

# Incident response SOP

Use this SOP for any unplanned loss of service in Meridian, StockAdvisor, JobSearch, Northwind or the AgenticAI apps.

## Steps

1. **Acknowledge** the alert within the time set for its severity (see `severity-matrix.png`).
2. **Open an incident channel** named `inc-<date>-<app>`. Post the symptom, start time and who is affected.
3. **Assign roles.** SEV1 and SEV2 need an incident lead and a separate communications owner. For SEV3 one person can do both.
4. **Check what changed.** Look at the last deployment, secret change and scheduled workflow run. Most of our incidents follow a change.
5. **Stabilise first.** Prefer a rollback or restart over a live fix. Save the logs before you restart, because Space logs are lost on restart.
6. **Update stakeholders** every 30 minutes for SEV1 and every 60 minutes for SEV2, even if nothing has changed.
7. **Confirm recovery** with a user-level check, not only a green health endpoint.
8. **Close** the incident. SEV1 and SEV2 need a postmortem within 5 working days.

## When to escalate

- No progress after 30 minutes on a SEV1: call the secondary on-call engineer.
- Suspected data loss or a leaked secret: treat as SEV1 whatever the user impact.
