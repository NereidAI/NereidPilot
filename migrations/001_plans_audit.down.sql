-- Copyright (C) 2026 NereidAI
-- SPDX-License-Identifier: Apache-2.0
-- Reverse of 001_plans_audit.up.sql. Destructive: drops all stored
-- Plans and audit records. Back up first.
DROP TABLE IF EXISTS audit_records;
DROP TABLE IF EXISTS plans;
