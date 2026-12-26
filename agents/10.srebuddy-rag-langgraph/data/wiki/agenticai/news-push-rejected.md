---
title: "News workflow: push rejected or rebase conflict"
application: AgenticAI News
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-10-08
sample: true
---

# News workflow: push rejected or rebase conflict

## Symptom

The merge job ends with one of these:

- `Push failed after 3 attempts`
- `Rebase conflict — aborting, manual intervention needed`

## Cause

Another commit reached `main` during the run. The job retries three times by rebasing. It can't resolve a conflict in `news.json`.

## Fix

1. **Three failed attempts:** re-run the merge job. It normally works.
2. **Rebase conflict:** someone edited `news.json` by hand. Revert that edit, then re-run the workflow.
3. **`Permission denied` or `protected branch`:** a branch rule blocks the workflow. Allow GitHub Actions to push, or the digest stops every day.

Partial results are kept for **one day**. After that, re-running only the merge job fails, and you need a full run.

Two full runs never overlap. A second one waits for the first.
