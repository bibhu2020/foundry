---
title: "JobSearch Google sign-in fails"
application: JobSearch
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-10-19
sample: true
---

# JobSearch Google sign-in fails

Google is the only way to sign in. If it breaks, nobody new can get in. People already signed in keep working until their session ends.

| What the user sees | Cause | Fix |
|---|---|---|
| "Google sign-in is not configured on this server" | `GOOGLE_OAUTH_CLIENT_ID` or `GOOGLE_OAUTH_CLIENT_SECRET` missing | Add the secrets, restart |
| Google page: `redirect_uri_mismatch` | Callback address not registered | Add the full address in the Google Cloud console |
| "Sign-in expired" | Took too long, or used the Back button | Start again |
| "Sign-in could not be verified" | Cookie blocked or tampered request | Allow cookies; try a normal window |
| "Your Google account email is not verified" | Account problem at Google | User verifies their email |

## Two callback addresses are needed

- App sign-in: `/api/auth/google/callback`
- The separate Gmail connection used by auto-apply

If sign-in works but connecting Gmail doesn't, the second address is missing. Changes in the Google console can take several minutes to apply.
