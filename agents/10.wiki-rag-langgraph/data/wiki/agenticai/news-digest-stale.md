---
title: "News digest is out of date"
application: AgenticAI News
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-11-21
sample: true
---

# News digest is out of date

## How it updates

A workflow runs daily at 06:00 UTC. It gathers stories for 11 categories in parallel, merges them, saves `news.json` in the repository, then adds Hindi translations. The site reads that file from GitHub and caches it for **5 minutes**.

A new digest never needs a deployment. Don't rebuild the Space.

## Diagnose

| Symptom | Likely cause |
|---|---|
| Everything is old | The merge job failed or couldn't push. See `news-push-rejected.md` |
| One category is old | That category's job failed. The merge continues without it |
| English is new, Hindi is old | The translation jobs failed; they run second |
| No audio | `GH_MEDIA_TOKEN` expired, so audio files can't be saved |
| New in GitHub, old on the site | Wait 5 minutes, then hard refresh |

## Fix

Re-run the failed jobs in GitHub Actions. To run everything again, follow `news-manual-refresh-sop.docx`.

All categories failing at once usually means that `OPENROUTER_API_KEY` is invalid or out of credit.
