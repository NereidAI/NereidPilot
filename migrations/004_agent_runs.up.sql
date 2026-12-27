-- Copyright (C) 2026 NereidAI
-- SPDX-License-Identifier: Apache-2.0
-- Durable agent sessions, runs, steps, tool calls, transactional outbox,
-- processed edge events, audit-event-v2 records and application webhooks.
-- Purely additive: existing plans/audit/auth tables are untouched and no
-- historical rows are rewritten. JSON payloads are stored as JSONB; all
-- timestamps are timestamptz. Idempotency is enforced with a partial unique
-- index on (application_id, idempotency_key) where the key is non-empty.
CREATE TABLE IF NOT EXISTS agent_sessions (
    session_id TEXT PRIMARY KEY,
    application_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    correlation_id TEXT NOT NULL DEFAULT '',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS agent_runs (
    run_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id),
    application_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL DEFAULT 'default',
    idempotency_key TEXT NOT NULL DEFAULT '',
    request_hash TEXT NOT NULL DEFAULT '',
    correlation_id TEXT NOT NULL DEFAULT '',
    trigger_kind TEXT NOT NULL DEFAULT 'api',
    status TEXT NOT NULL DEFAULT 'queued',
    input_text TEXT NOT NULL DEFAULT '',
    work_request JSONB NOT NULL DEFAULT '{}'::jsonb,
    constraints_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    normalized_input JSONB NOT NULL DEFAULT '{}'::jsonb,
    plan_id TEXT NOT NULL DEFAULT '',
    plan_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    decision_id TEXT NOT NULL DEFAULT '',
    decision_version INTEGER,
    sage_result TEXT NOT NULL DEFAULT '',
    trace_ref TEXT NOT NULL DEFAULT '',
    report JSONB,
    result_code TEXT NOT NULL DEFAULT '',
    error_code TEXT,
    error_detail TEXT,
    lease_owner TEXT,
    lease_expires_at TIMESTAMPTZ,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    next_attempt_at TIMESTAMPTZ,
    cancel_requested BOOLEAN NOT NULL DEFAULT FALSE,
    dispatch_refs JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ
);

CREATE UNIQUE INDEX IF NOT EXISTS agent_runs_application_idempotency_uidx
    ON agent_runs (application_id, idempotency_key)
    WHERE idempotency_key <> '';

CREATE INDEX IF NOT EXISTS agent_runs_due_idx
    ON agent_runs (status, next_attempt_at, lease_expires_at, created_at);

CREATE INDEX IF NOT EXISTS agent_runs_session_idx
    ON agent_runs (session_id, created_at);

CREATE TABLE IF NOT EXISTS run_steps (
    run_id TEXT NOT NULL REFERENCES agent_runs(run_id) ON DELETE CASCADE,
    step_id TEXT NOT NULL,
    plan_id TEXT NOT NULL DEFAULT '',
    sequence INTEGER NOT NULL DEFAULT 0,
    tool TEXT NOT NULL DEFAULT '',
    capability TEXT NOT NULL DEFAULT '',
    device_id TEXT NOT NULL DEFAULT '',
    args JSONB NOT NULL DEFAULT '{}'::jsonb,
    canonical_hash TEXT NOT NULL DEFAULT '',
    risk TEXT NOT NULL DEFAULT '',
    decision_id TEXT NOT NULL DEFAULT '',
    decision_version INTEGER,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    result JSONB,
    error_code TEXT,
    error_detail TEXT,
    wire_reference JSONB,
    artifact_refs JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    PRIMARY KEY (run_id, step_id)
);

CREATE TABLE IF NOT EXISTS tool_calls (
    call_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES agent_runs(run_id) ON DELETE CASCADE,
    plan_id TEXT NOT NULL DEFAULT '',
    step_id TEXT NOT NULL DEFAULT '',
    sequence INTEGER NOT NULL DEFAULT 0,
    tool TEXT NOT NULL DEFAULT '',
    capability TEXT NOT NULL DEFAULT '',
    device_id TEXT NOT NULL DEFAULT '',
    args JSONB NOT NULL DEFAULT '{}'::jsonb,
    canonical_hash TEXT NOT NULL DEFAULT '',
    risk TEXT NOT NULL DEFAULT '',
    catalog_version TEXT NOT NULL DEFAULT '',
    mission_version TEXT NOT NULL DEFAULT '',
    decision_id TEXT NOT NULL DEFAULT '',
    decision_version INTEGER,
    token_present BOOLEAN NOT NULL DEFAULT FALSE,
    grant_id TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    result JSONB,
    error_code TEXT,
    error_detail TEXT,
    wire_reference JSONB,
    artifact_refs JSONB NOT NULL DEFAULT '[]'::jsonb,
    correlation JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS tool_calls_run_idx
    ON tool_calls (run_id, sequence, call_id);

CREATE TABLE IF NOT EXISTS outbox (
    id BIGSERIAL PRIMARY KEY,
    aggregate_type TEXT NOT NULL,
    aggregate_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    idempotency_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_owner TEXT,
    lease_expires_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    delivered_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS outbox_due_idx
    ON outbox (status, next_attempt_at, lease_expires_at);

CREATE INDEX IF NOT EXISTS outbox_aggregate_idx
    ON outbox (aggregate_type, aggregate_id, id);

CREATE TABLE IF NOT EXISTS agent_processed_events (
    event_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    payload_hash TEXT NOT NULL DEFAULT '',
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit_events (
    id BIGSERIAL PRIMARY KEY,
    run_id TEXT NOT NULL DEFAULT '',
    plan_id TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '',
    record JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS audit_events_run_idx ON audit_events (run_id, id);
CREATE INDEX IF NOT EXISTS audit_events_plan_idx ON audit_events (plan_id, id);

CREATE TABLE IF NOT EXISTS application_webhooks (
    webhook_id TEXT PRIMARY KEY,
    application_id TEXT NOT NULL,
    url TEXT NOT NULL,
    events JSONB NOT NULL DEFAULT '[]'::jsonb,
    description TEXT NOT NULL DEFAULT '',
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (application_id, url)
);
