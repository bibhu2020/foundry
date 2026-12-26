---
title: "Manage the JobSearch encryption key"
application: JobSearch
doc_type: SOP
status: Current
last_reviewed: 2026-10-03
sample: true
---

# Manage the JobSearch encryption key

`CREDENTIALS_ENC_KEY` encrypts portal passwords, Gmail tokens and saved site sessions.

## Symptom: HTTP 503 "CREDENTIALS_ENC_KEY not configured"

The key is missing. Restore the **original** key from the team vault and restart. Don't create a new one. Existing data can only be read with the original.

## Planned key change

There is no automatic re-encryption, so users must enter their details again.

1. Tell users 5 working days ahead.
2. Create the new key: `openssl rand -base64 32`. It must decode to exactly 32 bytes.
3. Save it in the vault. Keep the old key for 30 days.
4. Clear the encrypted values:

```sql
begin;
update user_apply_settings
  set portal_password_enc = null, gmail_refresh_token_enc = null, gmail_email = null;
delete from user_site_sessions;
commit;
```

5. Update the Space secret and restart.
6. Ask one test user to reconnect Gmail and save a portal password.

**Take a database backup before step 4.** Needs approval from the SRE lead.
