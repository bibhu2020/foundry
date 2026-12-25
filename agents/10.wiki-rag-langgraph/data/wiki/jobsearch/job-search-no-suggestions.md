---
title: "JobSearch returns no new suggestions"
application: JobSearch
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-10-09
sample: true
---

# JobSearch returns no new suggestions

A search runs only when the user starts it. There is no schedule, so "no new jobs today" may simply mean nobody ran it.

## Follow the steps in order

1. **Workflow:** open "Job Search Agent" in GitHub Actions. If it never started, check `GITHUB_TOKEN` and `GITHUB_WORKFLOW_REPO`.
2. **Sources:** the log shows results for each of the nine job sites. One or two at zero is normal, because sites block automated visits.
3. **Scoring:** only jobs that score **70 or more** are kept. If many were found and none kept, the profile is probably thin. Ask the user to fill in skills and experience.
4. **Results file:** look for `search_results/<user_id>/<date>.json` in the repository. If it is missing, the commit step failed.
5. **Import:** the browser starts the import when the workflow ends. If the user closed the page, the results are there but not imported. Ask them to open Suggestions again.

## All sources at zero

The runner's address is probably blocked. Re-run after an hour to get a different runner.
