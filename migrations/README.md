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
- `002_auth` — `local_users` for JIT-provisioned SSO identities.
- `003_user_settings` — per-user settings/profile overrides.
- `004_agent_runs` — durable generic Agent state: `agent_sessions`,
  `agent_runs` (with partial unique idempotency on
  `(application_id, idempotency_key)` and lease/recovery columns),
  `run_steps`, `tool_calls`, transactional `outbox`,
  `agent_processed_events`, `audit_events` (audit-event-v2 documents) and
  `application_webhooks`. The down script drops only these new tables.
