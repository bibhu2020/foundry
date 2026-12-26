---
title: "Meridian Space build fails"
application: Meridian
doc_type: Troubleshooting
status: Current
last_reviewed: 2026-10-30
sample: true
---

# Meridian Space build fails

The old version keeps running while a build fails, so there is usually no user impact. Treat it as SEV3.

## Common causes

| Build log | Fix |
|---|---|
| `npm ci` reports a lock file mismatch | Run `npm install --legacy-peer-deps`, commit `package-lock.json` |
| `Cannot find module '@nestjs/...'` | Dependency belongs in the single root `package.json` |
| Error while downloading Kokoro-82M | Hugging Face download problem; rebuild later |
| pip builds a package from source and fails | Confirm the Dockerfile upgrades pip before installing PyTorch |

## The build passed but nothing changed

1. Check that the deploy workflow ran on `main`.
2. Do a factory rebuild.
3. Hard-refresh the browser. Scripts and styles are cached for one year, but their names change with each build.

Meridian builds take longer than our other apps because the image includes PyTorch and the speech model.
