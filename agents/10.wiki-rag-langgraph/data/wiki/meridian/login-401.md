---
title: "Meridian sign-in problems and 401 errors"
application: Meridian
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-09-30
sample: true
---

# Meridian sign-in problems and 401 errors

## Everyone gets 401 when signing in

1. Check the database first. If `DATABASE_URL` is missing, the auth service uses an empty local database and no account exists.
2. Look for auth service errors in the Space logs.

## Sign-in works, then every action returns 401

Each service checks the token itself. If one service was built from a different version, it rejects tokens the others accept.

1. Note which paths fail: `/api/posts` is blog, `/api/media` is media.
2. Confirm that the last deployment completed. All services ship in one image, so a mismatch usually means a stale browser session.
3. Ask the user to sign out and in again. The token is kept in the browser's local storage.

## One user can't sign in

The account may be suspended. An administrator can check whether it is active.

## Agents get 401

Agents call `/api/mcp` with `MCP_API_KEY`, not a user token. See `mcp-endpoint-errors.md`.
