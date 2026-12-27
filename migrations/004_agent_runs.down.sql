-- Copyright (C) 2026 NereidAI
-- SPDX-License-Identifier: Apache-2.0
-- Roll back only the agent durable tables added by 004_agent_runs.
-- Existing plan/audit/auth/user-settings tables and rows are preserved.
DROP TABLE IF EXISTS application_webhooks;
DROP TABLE IF EXISTS audit_events;
DROP TABLE IF EXISTS agent_processed_events;
DROP TABLE IF EXISTS outbox;
DROP TABLE IF EXISTS tool_calls;
DROP TABLE IF EXISTS run_steps;
DROP TABLE IF EXISTS agent_runs;
DROP TABLE IF EXISTS agent_sessions;
