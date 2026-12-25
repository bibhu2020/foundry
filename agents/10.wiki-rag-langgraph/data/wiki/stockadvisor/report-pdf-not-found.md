---
title: "StockAdvisor 'PDF not found'"
application: StockAdvisor
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-07-28
sample: true
---

# StockAdvisor "PDF not found"

Reports are saved as PDFs in a GitHub repository. `ARTIFACTS_PATH` sets the location. The report text is in the database, so a missing PDF doesn't mean the report is lost.

## Checks

1. Open the agent's run log and search for the upload step.
2. **Upload failed with 401 or 403:** the `GH_TOKEN` secret in GitHub Actions has expired or can't write to the storage repository.
3. **Upload worked but the page shows an error:** the API can't read the file. Check `GITHUB_TOKEN` in the Space.
4. **Only old reports are missing:** `ARTIFACTS_PATH` changed. Old links still point to the previous location.

## Fix

Correct the token or path, then re-run the agent if the PDF is needed. Severity is SEV4 unless every report is affected.
