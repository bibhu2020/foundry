---
title: "Northwind front end shows a blank page"
application: Northwind
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-07-15
sample: true
---

# Northwind front end shows a blank page

1. Open the browser console and look for the first red error.

| Error | Cause | Fix |
|---|---|---|
| 404 for a `.js` file | Old page cached after a release | Hard refresh |
| `CORS` error | Gateway doesn't allow this address | Add the address to the gateway's CORS list |
| `ERR_CONNECTION_REFUSED` | Wrong API address built into the front end | Fix `.env.production`, rebuild |

2. The API address is fixed when the front end is **built**. Changing a variable on the running container does nothing.
3. Page loads but tables are empty: the API is returning an error with status 200. See `http-200-with-error-body.md`.

The front end is served by nginx on port 3011. Unknown paths return the main page, so a direct link never gives a 404.
