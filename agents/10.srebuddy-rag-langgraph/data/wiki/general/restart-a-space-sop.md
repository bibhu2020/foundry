---
title: "Restart a Hugging Face Space"
application: All
doc_type: SOP
status: Current
last_reviewed: 2026-11-18
sample: true
---

# Restart a Hugging Face Space

Applies to every app hosted on Hugging Face Spaces: Meridian, StockAdvisor, JobSearch, the Northwind gateway and weather API, and the AgenticAI apps. This page replaces `restart-a-space-sop-2025.md`.

## Before you restart

1. Copy the container logs from the Space's **Logs** tab into the incident channel. They are lost on restart.
2. Check for work in progress:
   - **JobSearch:** a restart fails every active auto-apply run with "Interrupted by restart".
   - **StockAdvisor:** agents run in GitHub Actions, so a restart doesn't stop them. Any schedule that falls inside the restart window is missed.

## Restart

1. Open the Space, then **Settings**, then **Restart this Space**.
2. Or use the API:

```bash
curl -X POST "https://huggingface.co/api/spaces/mishrabp/<space>/restart" \
  -H "Authorization: Bearer $HF_TOKEN"
```

3. If the container still fails, do a **Factory rebuild** from the same page. It rebuilds the image without the cache and takes longer. Meridian is the slowest because its image includes the speech model.

## Verify

| App | Check |
|---|---|
| Meridian | Home page loads and a post opens |
| StockAdvisor | `/api/health` answers and the dashboard loads |
| JobSearch | Sign-in page loads and a board opens |

**Never delete and recreate a Space.** That removes its secrets and settings.
