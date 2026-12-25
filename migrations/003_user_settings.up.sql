-- Copyright (C) 2026 NereidAI
-- SPDX-License-Identifier: Apache-2.0
-- Per-user settings (language, UI preferences) and profile edits.
CREATE TABLE IF NOT EXISTS user_settings (
    sub TEXT PRIMARY KEY,
    settings JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
