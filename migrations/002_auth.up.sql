-- Copyright (C) 2026 NereidAI
-- SPDX-License-Identifier: Apache-2.0
-- Local users JIT-provisioned from NS ticket identities (SSO standard §4.4).
CREATE TABLE IF NOT EXISTS local_users (
    sub TEXT PRIMARY KEY,
    email TEXT,
    preferred_username TEXT,
    name TEXT,
    roles JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Audit records gain the acting user (identity.sub), nullable for pre-auth
-- local-mode runs.
ALTER TABLE audit_records ADD COLUMN IF NOT EXISTS user_id TEXT;
