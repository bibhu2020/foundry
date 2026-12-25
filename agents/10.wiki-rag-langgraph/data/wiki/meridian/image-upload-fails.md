---
title: "Meridian image upload fails"
application: Meridian
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-10-17
sample: true
---

# Meridian image upload fails

## By error code

| Code | Cause | Fix |
|---|---|---|
| 413 | File is over 10 MB, the nginx limit for `/api/` | Ask the author to shrink the image |
| 401 | Session expired | Sign in again |
| 500 with `ECONNREFUSED` and port 3003 | Media service is down | See `api-500-econnrefused.md` |
| 500 with `timeout of 30000ms exceeded` | Slow upload to GitHub storage | Retry; check GitHub status |

nginx also has a 50 MB limit, but only for `/uploads/`. Uploads from the editor go through `/api/`, so **10 MB is the limit that matters**.

## Upload succeeds but the image doesn't show

1. Open the image URL directly.
2. A 404 can mean the weekly media clean-up removed it. The job runs on Sundays at 03:00 UTC and deletes files no post refers to. An image uploaded for an unsaved draft can be removed.
3. Restore the file from the Git history of the media store, then save the post.

## Uploads fail for everyone

Check `SECRET_TOKEN_GITHUB`. The media service uses it to store images, and uploads stop when it expires.
