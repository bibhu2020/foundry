---
title: "ADR-003: Keep news data in Git"
application: AgenticAI News
doc_type: Decision
status: Accepted
last_reviewed: 2026-05-06
sample: true
---

# ADR-003: Keep news data in Git

## Context

The news digest changes once a day. Rebuilding the app for every update took too long, and a database seemed too much for one small file.

## Decision

Save the digest as `news.json` in the repository. The app reads it from GitHub and caches it for 5 minutes. Audio goes to the separate `media` repository.

## Results

- A daily update doesn't need a deployment.
- Every version is in the history, so going back is easy.
- Workflow and developer commits can collide. The job rebases and tries three times.
- The app depends on GitHub being available.

## Rule

Nobody edits `news.json` by hand. An edit during a run causes a conflict that the job can't resolve.
