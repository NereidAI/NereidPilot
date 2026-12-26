# Database migrations

Numbered, paired PostgreSQL scripts (`.up.sql` / `.down.sql`), applied
explicitly with:

```bash
python -m nereidpilot.migrate up     # apply pending migrations
python -m nereidpilot.migrate down   # roll back the latest migration
```

Applied versions are tracked in `schema_migrations`. Never run
migrations from application startup; the database is provisioned by
the operator (locally: `docker compose -f deploy/docker-compose.dev.yml up`,
in the cluster: CloudNativePG).

- `001_plans_audit` — `plans` and `audit_records` tables, keyed by
  `plan_id` (contract §6 audit parity).
