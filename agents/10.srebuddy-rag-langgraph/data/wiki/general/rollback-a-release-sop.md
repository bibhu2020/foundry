---
title: "Roll back a release"
application: All
doc_type: SOP
status: Current
last_reviewed: 2026-11-12
sample: true
---

# Roll back a release

Meridian, StockAdvisor and JobSearch deploy when a commit reaches `main`. The workflow force-pushes `main` to the Hugging Face Space, which rebuilds the image. To roll back, revert the commit on `main`.

## Steps

1. Find the last good commit in the repository's Actions history.
2. Revert the bad change:

```bash
git checkout main && git pull
git revert --no-edit <bad-commit>
git push origin main
```

3. For a merge commit, add `-m 1` to `git revert`.
4. Watch the deploy workflow, then the Space build log.
5. Verify using the checks in `restart-a-space-sop.md`.

## Do not

- Don't push an old commit straight to the Space. The next push to `main` overwrites it and brings the fault back.
- Don't roll back code across a database change without checking the schema. StockAdvisor and Northwind don't change the schema automatically. Meridian does, on startup, so a rollback can alter tables.

## Northwind on Kubernetes

```bash
kubectl rollout undo deployment/apigateway-nestjs -n $NS
kubectl rollout status deployment/apigateway-nestjs -n $NS
```
