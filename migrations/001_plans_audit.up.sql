-- Copyright (C) 2026 NereidAI
-- SPDX-License-Identifier: Apache-2.0
-- Persistent storage for Plans and audit records.
-- Applied explicitly via `python -m nereidpilot.migrate up`;
-- never from application startup (treaty §9).
CREATE TABLE IF NOT EXISTS plans (
    plan_id TEXT PRIMARY KEY,
    intent TEXT NOT NULL,
    payload JSONB NOT NULL,
    sage_result TEXT NOT NULL,
    dispatched BOOLEAN NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit_records (
    id SERIAL PRIMARY KEY,
    plan_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    decision_version INTEGER NOT NULL,
    device_id TEXT,
    confirmation_token_present BOOLEAN NOT NULL,
    result TEXT NOT NULL,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS audit_records_plan_id_idx ON audit_records (plan_id);
