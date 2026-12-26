---
title: "JobSearch Space won't start"
application: JobSearch
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-11-08
sample: true
---

# JobSearch Space won't start

## Key fact

The container applies the database schema **before** it starts any service. If that step fails, the container stops. **A database problem therefore looks like a crash loop.**

## Read the log

| Last line you see | Meaning |
|---|---|
| `Applying database schema…` followed by an error | Database problem |
| `Starting services…` followed by a gateway error | Bad or missing setting |
| `Starting services…` and only `agents` restarting | Python agent service problem; the board still works |

## Fix a database failure

1. Test the connection: `../general/database-connection-troubleshooting.md`.
2. If the URL was changed recently, correct it in the Space secrets.
3. Restart the Space. The schema step is safe to run again.

## Fix an agents failure

The site loads, but generating documents, analysing a profile and auto-apply all fail. Look for a missing `OPENAI_API_KEY` or `GEMINI_API_KEY`, or a Python import error after a release. Roll back if it followed a release.

## Impact

Database failure: SEV1, nobody can use the app. Agents only: SEV2.
