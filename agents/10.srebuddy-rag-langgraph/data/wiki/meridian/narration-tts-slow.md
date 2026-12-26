---
title: "Meridian narration is slow or missing"
application: Meridian
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-11-02
sample: true
---

# Meridian narration is slow or missing

## What is normal

Speech is generated on CPU by one worker, one request at a time.

| Text | Expected time |
|---|---|
| Short passage | 5 to 15 seconds |
| Full article of 1,200 to 1,800 words | Several minutes |

Don't restart because an article takes a few minutes. That loses the work and starts again.

## Narration fails

1. **504 after about 15 minutes:** the text is too long. The speech service stops at 900 seconds and nginx at 910. Split the article.
2. **Immediate error:** the speech service is down. Search the logs for `tts`.
3. **`tts` exited with code 0:** supervisor treats that as a normal stop and won't restart it. Restart the Space.

## Narration slows the whole site

The container shares its CPU between all services. Stop generating narration at busy times and wait for the queue to clear.

## Keep the two timeouts in step

If you raise the speech service timeout, raise the nginx `/api/` timeout too. nginx must stay higher.
