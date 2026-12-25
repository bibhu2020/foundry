---
title: "JobSearch document generation fails"
application: JobSearch
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-09-11
sample: true
---

# JobSearch document generation fails

Covers cover letters, rewritten CVs, interview questions and company briefs.

## Text generation fails

1. "No resume text available": the user hasn't uploaded a CV, or it is a scanned image with no text.
2. An LLM error: both OpenAI and Gemini failed. See `../general/llm-provider-outage.md`.
3. No reply at all: the agents service on port 8000 is down.

## Text works but the PDF fails

PDFs are made with a Chromium browser in the container.

| Log | Fix |
|---|---|
| `Executable doesn't exist` | Chromium missing from the image; factory rebuild |
| `Target closed` or `Browser closed` | Out of memory; wait for auto-apply runs to end, then retry |

## PDF made but the download fails

Files are stored in GitHub. Check that `GITHUB_TOKEN` is valid and has the `repo` scope.
