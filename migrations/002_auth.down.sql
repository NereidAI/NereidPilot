-- Copyright (C) 2026 NereidAI
-- SPDX-License-Identifier: Apache-2.0
ALTER TABLE audit_records DROP COLUMN IF EXISTS user_id;
DROP TABLE IF EXISTS local_users;
