---
title: "Run a Northwind database migration"
application: Northwind
doc_type: SOP
status: Current
last_reviewed: 2026-10-14
sample: true
---

# Run a Northwind database migration

The Northwind API doesn't change its schema at startup. Someone must run migrations by hand, from `nestjs/northwind`.

## Steps

1. Take a backup, or create a Neon branch.
2. Confirm the target. The command uses `DATABASE_URL` from your shell:

```bash
echo "$DATABASE_URL" | sed -E 's#//[^@]+@#//***@#'
```

3. Run the migration:

```bash
npm run migration-run
```

4. Deploy the API version that needs the new schema.
5. Open an order and a customer to check.

## Roll back

```bash
npm run migration-revert
```

This undoes **one** migration. Repeat it for more. Roll back the API first.

## Missed migration

`column ... does not exist` or `relation ... does not exist` straight after a release means that this SOP was skipped. Run the migration. You don't need to roll back.

**Never run `npm run seed` against production.** It loads demo data.
