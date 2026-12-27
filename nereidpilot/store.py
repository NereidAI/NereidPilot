# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""PostgreSQL persistence for Plans, audit records and durable agent state.

Production runs on PostgreSQL (CloudNativePG in the cluster);
``DATABASE_URL`` is the only connection fact. The in-memory store is kept
for tests and local runs without a database. Durable run/step/tool-call/
outbox writes are transactional (one Postgres transaction per transition),
with ``FOR UPDATE SKIP LOCKED`` leases for workers and partial unique
idempotency on ``(application_id, idempotency_key)``.
"""

from __future__ import annotations

import json
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .agent_models import (
    AgentSession,
    OutboxRecord,
    RunRecord,
    StepRecord,
    ToolCallRecord,
    WebhookRecord,
    now_iso,
)
from .audit import AuditRecord
from .auth import Identity
from .plan import Plan


class IdempotencyConflictError(ValueError):
    """Same (application_id, idempotency_key) reused with a different payload."""


class PlanStore(Protocol):
    """Persistence boundary for Plans and their legacy audit trail."""

    def save_plan(self, plan: Plan, intent: str, dispatched: bool) -> None: ...
    def save_audit(self, record: AuditRecord) -> None: ...
    def list_audit(self) -> list[AuditRecord]: ...
    def get_plan(self, plan_id: str) -> dict[str, object] | None: ...
    def upsert_user(self, identity: Identity) -> None: ...
    def dashboard_stats(self) -> dict[str, object]: ...
    def get_settings(self, sub: str) -> dict[str, object]: ...
    def save_settings(self, sub: str, settings: dict[str, object]) -> None: ...
    def update_profile(self, sub: str, name: str | None, username: str | None) -> None: ...


class AgentStore(Protocol):
    """Persistence boundary for sessions/runs/steps/tool calls/outbox."""

    def create_session(self, session: AgentSession) -> AgentSession: ...
    def get_session(self, session_id: str) -> AgentSession | None: ...
    def create_run_idempotent(
        self,
        run: RunRecord,
        outbox_events: list[OutboxRecord],
        audit_events: list[dict[str, object]],
    ) -> tuple[RunRecord, bool]: ...
    def get_run(self, run_id: str) -> RunRecord | None: ...
    def save_run_transition(
        self,
        run: RunRecord,
        steps: list[StepRecord],
        tool_calls: list[ToolCallRecord],
        audit_events: list[dict[str, object]],
        outbox_events: list[OutboxRecord],
        processed_events: list[tuple[str, str]] | None = None,
    ) -> None: ...
    def request_run_cancel(
        self,
        run_id: str,
        outbox_event: OutboxRecord,
        audit_event: dict[str, object] | None = None,
    ) -> RunRecord | None: ...
    def claim_due_run(
        self, worker_id: str, lease_seconds: int, now: str
    ) -> RunRecord | None: ...
    def claim_waiting_run(
        self, worker_id: str, lease_seconds: int, now: str
    ) -> RunRecord | None: ...
    def list_run_steps(self, run_id: str) -> list[StepRecord]: ...
    def list_tool_calls(self, run_id: str) -> list[ToolCallRecord]: ...
    def list_run_events(self, run_id: str) -> list[OutboxRecord]: ...
    def is_event_processed(self, event_id: str) -> bool: ...
    def claim_due_outbox(
        self, worker_id: str, lease_seconds: int, now: str
    ) -> OutboxRecord | None: ...
    def mark_outbox_delivered(self, outbox_id: int, worker_id: str, now: str) -> None: ...
    def mark_outbox_retry(
        self,
        outbox_id: int,
        *,
        status: str,
        next_attempt_at: str,
        last_error: str,
        now: str,
        worker_id: str = "",
    ) -> None: ...
    def save_webhook(self, webhook: WebhookRecord) -> WebhookRecord: ...
    def list_webhooks(self, application_id: str) -> list[WebhookRecord]: ...
    def save_audit_event(self, record: dict[str, object]) -> None: ...
    def list_audit_events(
        self, run_id: str | None = None, plan_id: str | None = None
    ) -> list[dict[str, object]]: ...


class Store(PlanStore, AgentStore, Protocol):
    """Complete persistence protocol used by the API and worker."""


_RUN_COLS = (
    "run_id",
    "session_id",
    "application_id",
    "tenant_id",
    "idempotency_key",
    "request_hash",
    "correlation_id",
    "trigger_kind",
    "status",
    "input_text",
    "work_request",
    "constraints_json",
    "normalized_input",
    "plan_id",
    "plan_ids",
    "decision_id",
    "decision_version",
    "sage_result",
    "trace_ref",
    "report",
    "result_code",
    "error_code",
    "error_detail",
    "lease_owner",
    "lease_expires_at",
    "attempt_count",
    "max_attempts",
    "next_attempt_at",
    "cancel_requested",
    "dispatch_refs",
    "created_at",
    "updated_at",
    "started_at",
    "completed_at",
)
_RUN_SELECT = ", ".join(_RUN_COLS)
_RUN_UPDATE_SET = ", ".join(f"{column}=%s" for column in _RUN_COLS[1:])

_STEP_COLS = (
    "run_id",
    "step_id",
    "plan_id",
    "sequence",
    "tool",
    "capability",
    "device_id",
    "args",
    "canonical_hash",
    "risk",
    "decision_id",
    "decision_version",
    "status",
    "attempts",
    "result",
    "error_code",
    "error_detail",
    "wire_reference",
    "artifact_refs",
    "created_at",
    "updated_at",
    "started_at",
    "completed_at",
)
_TOOL_COLS = (
    "call_id",
    "run_id",
    "plan_id",
    "step_id",
    "sequence",
    "tool",
    "capability",
    "device_id",
    "args",
    "canonical_hash",
    "risk",
    "catalog_version",
    "mission_version",
    "decision_id",
    "decision_version",
    "token_present",
    "grant_id",
    "status",
    "attempts",
    "result",
    "error_code",
    "error_detail",
    "wire_reference",
    "artifact_refs",
    "correlation",
    "created_at",
    "updated_at",
    "started_at",
    "completed_at",
)
_OUTBOX_COLS = (
    "id",
    "aggregate_type",
    "aggregate_id",
    "event_type",
    "payload",
    "idempotency_key",
    "status",
    "attempts",
    "max_attempts",
    "next_attempt_at",
    "lease_owner",
    "lease_expires_at",
    "last_error",
    "created_at",
    "delivered_at",
)


def _json_text(value: object) -> Jsonb:
    return Jsonb(value, dumps=lambda item: json.dumps(item, separators=(",", ":"), default=str))


def _ts_required(value: str | None) -> datetime:
    parsed = _parse_time(value)
    return parsed or datetime.now(UTC)


def _ts_optional(value: str | None) -> datetime | None:
    return _parse_time(value) if value else None


def _iso_or_none(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    return str(value)


def _iso_required(value: object) -> str:
    return _iso_or_none(value) or ""


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    except ValueError:
        return None


def _plus_seconds(now: str, seconds: int) -> str:
    parsed = _parse_time(now) or datetime.now(UTC)
    return (parsed + timedelta(seconds=seconds)).isoformat()


def _map_of(value: object) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    return {}


def _list_of(value: object) -> list[Any]:
    if isinstance(value, list):
        return list(value)
    return []


def _run_from_row(row: dict[str, Any]) -> RunRecord:
    return RunRecord(
        run_id=str(row.get("run_id") or ""),
        session_id=str(row.get("session_id") or ""),
        application_id=str(row.get("application_id") or ""),
        tenant_id=str(row.get("tenant_id") or "default"),
        idempotency_key=str(row.get("idempotency_key") or ""),
        request_hash=str(row.get("request_hash") or ""),
        correlation_id=str(row.get("correlation_id") or ""),
        trigger_kind=str(row.get("trigger_kind") or "api"),
        status=str(row.get("status") or "queued"),
        input_text=str(row.get("input_text") or ""),
        work_request=_map_of(row.get("work_request")),
        constraints=_map_of(row.get("constraints_json")),
        normalized_input=_map_of(row.get("normalized_input")),
        plan_id=str(row.get("plan_id") or ""),
        plan_ids=[str(item) for item in _list_of(row.get("plan_ids"))],
        decision_id=str(row.get("decision_id") or ""),
        decision_version=(
            int(row["decision_version"])
            if row.get("decision_version") is not None
            else None
        ),
        sage_result=str(row.get("sage_result") or ""),
        trace_ref=str(row.get("trace_ref") or ""),
        report=(
            _map_of(row.get("report"))
            if isinstance(row.get("report"), dict)
            else None
        ),
        result_code=str(row.get("result_code") or ""),
        error_code=(
            str(row["error_code"]) if row.get("error_code") is not None else None
        ),
        error_detail=(
            str(row["error_detail"]) if row.get("error_detail") is not None else None
        ),
        lease_owner=(
            str(row["lease_owner"]) if row.get("lease_owner") is not None else None
        ),
        lease_expires_at=_iso_or_none(row.get("lease_expires_at")),
        attempt_count=int(row.get("attempt_count") or 0),
        max_attempts=int(row.get("max_attempts") or 3),
        next_attempt_at=_iso_or_none(row.get("next_attempt_at")),
        cancel_requested=bool(row.get("cancel_requested", False)),
        dispatch_refs=[
            dict(item)
            for item in _list_of(row.get("dispatch_refs"))
            if isinstance(item, dict)
        ],
        created_at=_iso_required(row.get("created_at")),
        updated_at=_iso_required(row.get("updated_at")),
        started_at=_iso_or_none(row.get("started_at")),
        completed_at=_iso_or_none(row.get("completed_at")),
    )


def _run_values(run: RunRecord) -> tuple[object, ...]:
    return (
        run.run_id,
        run.session_id,
        run.application_id,
        run.tenant_id,
        run.idempotency_key,
        run.request_hash,
        run.correlation_id,
        run.trigger_kind,
        run.status,
        run.input_text,
        _json_text(run.work_request),
        _json_text(run.constraints),
        _json_text(run.normalized_input),
        run.plan_id,
        _json_text(run.plan_ids),
        run.decision_id,
        run.decision_version,
        run.sage_result,
        run.trace_ref,
        _json_text(run.report) if run.report is not None else None,
        run.result_code,
        run.error_code,
        run.error_detail,
        run.lease_owner,
        _ts_optional(run.lease_expires_at),
        run.attempt_count,
        run.max_attempts,
        _ts_optional(run.next_attempt_at),
        run.cancel_requested,
        _json_text(run.dispatch_refs),
        _ts_required(run.created_at),
        _ts_required(run.updated_at),
        _ts_optional(run.started_at),
        _ts_optional(run.completed_at),
    )


def _step_from_row(row: dict[str, Any]) -> StepRecord:
    return StepRecord(
        run_id=str(row.get("run_id") or ""),
        step_id=str(row.get("step_id") or ""),
        plan_id=str(row.get("plan_id") or ""),
        sequence=int(row.get("sequence") or 0),
        tool=str(row.get("tool") or ""),
        capability=str(row.get("capability") or ""),
        device_id=str(row.get("device_id") or ""),
        args=_map_of(row.get("args")),
        canonical_hash=str(row.get("canonical_hash") or ""),
        risk=str(row.get("risk") or ""),
        decision_id=str(row.get("decision_id") or ""),
        decision_version=(
            int(row["decision_version"])
            if row.get("decision_version") is not None
            else None
        ),
        status=str(row.get("status") or "pending"),
        attempts=int(row.get("attempts") or 0),
        result=_map_of(row.get("result")) if isinstance(row.get("result"), dict) else None,
        error_code=(
            str(row["error_code"]) if row.get("error_code") is not None else None
        ),
        error_detail=(
            str(row["error_detail"]) if row.get("error_detail") is not None else None
        ),
        wire_reference=(
            _map_of(row.get("wire_reference"))
            if isinstance(row.get("wire_reference"), dict)
            else None
        ),
        artifact_refs=[
            dict(item)
            for item in _list_of(row.get("artifact_refs"))
            if isinstance(item, dict)
        ],
        created_at=_iso_required(row.get("created_at")),
        updated_at=_iso_required(row.get("updated_at")),
        started_at=_iso_or_none(row.get("started_at")),
        completed_at=_iso_or_none(row.get("completed_at")),
    )


def _step_values(step: StepRecord) -> tuple[object, ...]:
    return (
        step.run_id,
        step.step_id,
        step.plan_id,
        step.sequence,
        step.tool,
        step.capability,
        step.device_id,
        _json_text(step.args),
        step.canonical_hash,
        step.risk,
        step.decision_id,
        step.decision_version,
        step.status,
        step.attempts,
        _json_text(step.result) if step.result is not None else None,
        step.error_code,
        step.error_detail,
        _json_text(step.wire_reference) if step.wire_reference is not None else None,
        _json_text(step.artifact_refs),
        _ts_required(step.created_at),
        _ts_required(step.updated_at),
        _ts_optional(step.started_at),
        _ts_optional(step.completed_at),
    )


def _tool_from_row(row: dict[str, Any]) -> ToolCallRecord:
    return ToolCallRecord(
        call_id=str(row.get("call_id") or ""),
        run_id=str(row.get("run_id") or ""),
        plan_id=str(row.get("plan_id") or ""),
        step_id=str(row.get("step_id") or ""),
        sequence=int(row.get("sequence") or 0),
        tool=str(row.get("tool") or ""),
        capability=str(row.get("capability") or ""),
        device_id=str(row.get("device_id") or ""),
        args=_map_of(row.get("args")),
        canonical_hash=str(row.get("canonical_hash") or ""),
        risk=str(row.get("risk") or ""),
        catalog_version=str(row.get("catalog_version") or ""),
        mission_version=str(row.get("mission_version") or ""),
        decision_id=str(row.get("decision_id") or ""),
        decision_version=(
            int(row["decision_version"])
            if row.get("decision_version") is not None
            else None
        ),
        token_present=bool(row.get("token_present", False)),
        grant_id=str(row.get("grant_id") or ""),
        status=str(row.get("status") or "pending"),
        attempts=int(row.get("attempts") or 0),
        result=_map_of(row.get("result")) if isinstance(row.get("result"), dict) else None,
        error_code=(
            str(row["error_code"]) if row.get("error_code") is not None else None
        ),
        error_detail=(
            str(row["error_detail"]) if row.get("error_detail") is not None else None
        ),
        wire_reference=(
            _map_of(row.get("wire_reference"))
            if isinstance(row.get("wire_reference"), dict)
            else None
        ),
        artifact_refs=[
            dict(item)
            for item in _list_of(row.get("artifact_refs"))
            if isinstance(item, dict)
        ],
        correlation={
            str(key): str(value)
            for key, value in _map_of(row.get("correlation")).items()
        },
        created_at=_iso_required(row.get("created_at")),
        updated_at=_iso_required(row.get("updated_at")),
        started_at=_iso_or_none(row.get("started_at")),
        completed_at=_iso_or_none(row.get("completed_at")),
    )


def _tool_values(call: ToolCallRecord) -> tuple[object, ...]:
    return (
        call.call_id,
        call.run_id,
        call.plan_id,
        call.step_id,
        call.sequence,
        call.tool,
        call.capability,
        call.device_id,
        _json_text(call.args),
        call.canonical_hash,
        call.risk,
        call.catalog_version,
        call.mission_version,
        call.decision_id,
        call.decision_version,
        call.token_present,
        call.grant_id,
        call.status,
        call.attempts,
        _json_text(call.result) if call.result is not None else None,
        call.error_code,
        call.error_detail,
        _json_text(call.wire_reference) if call.wire_reference is not None else None,
        _json_text(call.artifact_refs),
        _json_text(call.correlation),
        _ts_required(call.created_at),
        _ts_required(call.updated_at),
        _ts_optional(call.started_at),
        _ts_optional(call.completed_at),
    )


def _outbox_from_row(row: dict[str, Any]) -> OutboxRecord:
    return OutboxRecord(
        id=int(row.get("id") or 0),
        aggregate_type=str(row.get("aggregate_type") or ""),
        aggregate_id=str(row.get("aggregate_id") or ""),
        event_type=str(row.get("event_type") or ""),
        payload=_map_of(row.get("payload")),
        idempotency_key=str(row.get("idempotency_key") or ""),
        status=str(row.get("status") or "pending"),
        attempts=int(row.get("attempts") or 0),
        max_attempts=int(row.get("max_attempts") or 5),
        next_attempt_at=_iso_or_none(row.get("next_attempt_at")),
        lease_owner=(
            str(row["lease_owner"]) if row.get("lease_owner") is not None else None
        ),
        lease_expires_at=_iso_or_none(row.get("lease_expires_at")),
        last_error=(
            str(row["last_error"]) if row.get("last_error") is not None else None
        ),
        created_at=_iso_required(row.get("created_at")),
        delivered_at=_iso_or_none(row.get("delivered_at")),
    )


def _outbox_values(event: OutboxRecord) -> tuple[object, ...]:
    return (
        event.aggregate_type,
        event.aggregate_id,
        event.event_type,
        _json_text(event.payload),
        event.idempotency_key,
        event.status,
        event.attempts,
        event.max_attempts,
        _ts_required(event.next_attempt_at or now_iso()),
        event.lease_owner,
        _ts_optional(event.lease_expires_at),
        event.last_error,
        _ts_required(event.created_at or now_iso()),
        _ts_optional(event.delivered_at),
    )


def _webhook_from_row(row: dict[str, Any]) -> WebhookRecord:
    return WebhookRecord(
        webhook_id=str(row.get("webhook_id") or ""),
        application_id=str(row.get("application_id") or ""),
        url=str(row.get("url") or ""),
        events=[str(item) for item in _list_of(row.get("events"))],
        description=str(row.get("description") or ""),
        active=bool(row.get("active", True)),
        created_at=_iso_required(row.get("created_at")),
        updated_at=_iso_required(row.get("updated_at")),
    )


def _session_from_row(row: dict[str, Any]) -> AgentSession:
    return AgentSession(
        session_id=str(row.get("session_id") or ""),
        application_id=str(row.get("application_id") or ""),
        tenant_id=str(row.get("tenant_id") or "default"),
        correlation_id=str(row.get("correlation_id") or ""),
        metadata=_map_of(row.get("metadata")),
        created_by=str(row.get("created_by") or ""),
        created_at=_iso_required(row.get("created_at")),
        updated_at=_iso_required(row.get("updated_at")),
    )


class PostgresStore:
    """PostgreSQL-backed store; requires migrations applied first."""

    def __init__(self, database_url: str) -> None:
        self._conn = psycopg.connect(database_url, autocommit=False)

    # -- legacy plans/auth/settings -------------------------------------
    def save_plan(self, plan: Plan, intent: str, dispatched: bool) -> None:
        """Insert the Plan payload; fails if the plan_id already exists."""
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO plans (plan_id, intent, payload, sage_result, dispatched) "
                "VALUES (%s, %s, %s, %s, %s)",
                (
                    plan.plan_id,
                    intent,
                    json.dumps(plan.model_dump(exclude_none=True)),
                    str(plan.sage_evaluation["result"]),
                    dispatched,
                ),
            )
        self._conn.commit()

    def save_audit(self, record: AuditRecord) -> None:
        """Append one legacy audit record (contract §6 fields)."""
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO audit_records (plan_id, decision_id, decision_version, "
                "device_id, confirmation_token_present, result, timestamp) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    record.plan_id,
                    record.decision_id,
                    record.decision_version,
                    record.device_id,
                    record.confirmation_token_present,
                    record.result,
                    record.timestamp,
                ),
            )
        self._conn.commit()

    def get_plan(self, plan_id: str) -> dict[str, object] | None:
        """Return the stored Plan payload plus intent and dispatch flag."""
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT payload, intent, sage_result, dispatched "
                "FROM plans WHERE plan_id = %s",
                (plan_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            return {
                "plan": row[0],
                "intent": row[1],
                "sage_result": row[2],
                "dispatched": row[3],
            }

    def list_audit(self) -> list[AuditRecord]:
        """Return audit records, newest first."""
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT plan_id, decision_id, decision_version, device_id, "
                "confirmation_token_present, result, timestamp "
                "FROM audit_records ORDER BY id DESC"
            )
            return [
                AuditRecord(
                    plan_id=row[0],
                    decision_id=row[1],
                    decision_version=row[2],
                    device_id=row[3],
                    confirmation_token_present=row[4],
                    result=row[5],
                    timestamp=str(row[6]),
                )
                for row in cur.fetchall()
            ]

    def dashboard_stats(self) -> dict[str, object]:
        """Aggregate counts for the dashboard (plans, verdicts, dispatch)."""
        with self._conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM plans")
            total = int(cur.fetchone()[0])  # type: ignore[index]
            cur.execute("SELECT count(*) FROM plans WHERE dispatched")
            dispatched = int(cur.fetchone()[0])  # type: ignore[index]
            cur.execute("SELECT count(*) FROM audit_records")
            audits = int(cur.fetchone()[0])  # type: ignore[index]
            cur.execute(
                "SELECT sage_result, count(*) FROM plans GROUP BY sage_result ORDER BY sage_result"
            )
            verdicts = {row[0]: row[1] for row in cur.fetchall()}
        return {
            "total_plans": total,
            "dispatched": dispatched,
            "audit_records": audits,
            "verdicts": verdicts,
        }

    def upsert_user(self, identity: Identity) -> None:
        """JIT-provision/update the local user keyed by ``sub``."""
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO local_users (sub, email, preferred_username, name, roles, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, now()) "
                "ON CONFLICT (sub) DO UPDATE SET email = EXCLUDED.email, "
                "preferred_username = EXCLUDED.preferred_username, name = EXCLUDED.name, "
                "roles = EXCLUDED.roles, updated_at = now()",
                (
                    identity.sub,
                    identity.email,
                    identity.preferred_username,
                    identity.name,
                    json.dumps(identity.roles),
                ),
            )
        self._conn.commit()

    def get_settings(self, sub: str) -> dict[str, object]:
        """Return stored settings for a user (empty dict if unset)."""
        with self._conn.cursor() as cur:
            cur.execute("SELECT settings FROM user_settings WHERE sub = %s", (sub,))
            row = cur.fetchone()
            return dict(row[0]) if row else {}

    def save_settings(self, sub: str, settings: dict[str, object]) -> None:
        """Persist (replace) the user's settings JSON."""
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO user_settings (sub, settings, updated_at) VALUES (%s, %s, now()) "
                "ON CONFLICT (sub) DO UPDATE SET settings = EXCLUDED.settings, updated_at = now()",
                (sub, json.dumps(settings)),
            )
        self._conn.commit()

    def update_profile(self, sub: str, name: str | None, username: str | None) -> None:
        """Edit local user name/username (email and roles stay server-owned)."""
        with self._conn.cursor() as cur:
            cur.execute(
                "UPDATE local_users SET name = %s, preferred_username = %s, updated_at = now() "
                "WHERE sub = %s",
                (name, username, sub),
            )
        self._conn.commit()

    # -- durable agent persistence --------------------------------------
    def create_session(self, session: AgentSession) -> AgentSession:
        """Persist one durable agent session."""
        with self._conn.transaction():
            self._conn.execute(
                "INSERT INTO agent_sessions (session_id, application_id, tenant_id, "
                "correlation_id, metadata, created_by, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    session.session_id,
                    session.application_id,
                    session.tenant_id,
                    session.correlation_id,
                    _json_text(session.metadata),
                    session.created_by,
                    _ts_required(session.created_at),
                    _ts_required(session.updated_at),
                ),
            )
        return session

    def get_session(self, session_id: str) -> AgentSession | None:
        """Return one durable session by id."""
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT session_id, application_id, tenant_id, correlation_id, "
                "metadata, created_by, created_at, updated_at "
                "FROM agent_sessions WHERE session_id = %s",
                (session_id,),
            )
            row = cur.fetchone()
        return _session_from_row(row) if row else None

    def _insert_audit_event(self, record: dict[str, object]) -> None:
        self._conn.execute(
            "INSERT INTO audit_events (run_id, plan_id, result, record, created_at) "
            "VALUES (%s, %s, %s, %s, %s)",
            (
                str(record.get("run_id") or ""),
                str(record.get("plan_id") or ""),
                str(record.get("result") or ""),
                _json_text(record),
                _ts_required(str(record.get("timestamp") or now_iso())),
            ),
        )

    def _insert_outbox(self, event: OutboxRecord) -> None:
        self._conn.execute(
            "INSERT INTO outbox (aggregate_type, aggregate_id, event_type, payload, "
            "idempotency_key, status, attempts, max_attempts, next_attempt_at, "
            "lease_owner, lease_expires_at, last_error, created_at, delivered_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (idempotency_key) DO NOTHING",
            _outbox_values(event),
        )

    def create_run_idempotent(
        self,
        run: RunRecord,
        outbox_events: list[OutboxRecord],
        audit_events: list[dict[str, object]],
    ) -> tuple[RunRecord, bool]:
        """Insert a run or return the existing idempotent row atomically."""
        placeholders = ", ".join(["%s"] * len(_RUN_COLS))
        insert_sql = (
            f"INSERT INTO agent_runs ({', '.join(_RUN_COLS)}) VALUES ({placeholders}) "
        )
        if run.idempotency_key:
            insert_sql += (
                "ON CONFLICT (application_id, idempotency_key) "
                "WHERE idempotency_key <> '' DO NOTHING "
            )
        insert_sql += "RETURNING run_id"
        with self._conn.transaction():
            row = self._conn.execute(insert_sql, _run_values(run)).fetchone()
            if row is not None:
                for event in outbox_events:
                    self._insert_outbox(event)
                for audit in audit_events:
                    self._insert_audit_event(audit)
                return run, True
            with self._conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    f"SELECT {_RUN_SELECT} FROM agent_runs "
                    "WHERE application_id = %s AND idempotency_key = %s",
                    (run.application_id, run.idempotency_key),
                )
                existing_row = cur.fetchone()
            if existing_row is None:
                raise IdempotencyConflictError(
                    "idempotency conflict but no existing run was found"
                )
            existing = _run_from_row(existing_row)
            if existing.request_hash != run.request_hash:
                raise IdempotencyConflictError(
                    "idempotency_key reused with a different run request"
                )
            return existing, False

    def get_run(self, run_id: str) -> RunRecord | None:
        """Return one durable run by id."""
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"SELECT {_RUN_SELECT} FROM agent_runs WHERE run_id = %s", (run_id,)
            )
            row = cur.fetchone()
        return _run_from_row(row) if row else None

    def save_run_transition(
        self,
        run: RunRecord,
        steps: list[StepRecord],
        tool_calls: list[ToolCallRecord],
        audit_events: list[dict[str, object]],
        outbox_events: list[OutboxRecord],
        processed_events: list[tuple[str, str]] | None = None,
    ) -> None:
        """Persist run/steps/tool-calls/audit/outbox in one transaction."""
        step_placeholders = ", ".join(["%s"] * len(_STEP_COLS))
        step_update = ", ".join(
            f"{column}=EXCLUDED.{column}" for column in _STEP_COLS[2:]
        )
        step_sql = (
            f"INSERT INTO run_steps ({', '.join(_STEP_COLS)}) "
            f"VALUES ({step_placeholders}) "
            "ON CONFLICT (run_id, step_id) DO UPDATE SET "
            f"{step_update}"
        )
        tool_placeholders = ", ".join(["%s"] * len(_TOOL_COLS))
        tool_update = ", ".join(
            f"{column}=EXCLUDED.{column}" for column in _TOOL_COLS[1:]
        )
        tool_sql = (
            f"INSERT INTO tool_calls ({', '.join(_TOOL_COLS)}) "
            f"VALUES ({tool_placeholders}) "
            f"ON CONFLICT (call_id) DO UPDATE SET {tool_update}"
        )
        update_set = _RUN_UPDATE_SET.replace(
            "cancel_requested=EXCLUDED.cancel_requested",
            "cancel_requested=agent_runs.cancel_requested OR EXCLUDED.cancel_requested",
        )
        with self._conn.transaction():
            values = _run_values(run)
            cur = self._conn.execute(
                f"UPDATE agent_runs SET {update_set} WHERE run_id = %s",
                (*values[1:], run.run_id),
            )
            if cur.rowcount == 0:
                raise KeyError(f"run not found: {run.run_id}")
            for step in steps:
                self._conn.execute(step_sql, _step_values(step))
            for call in tool_calls:
                self._conn.execute(tool_sql, _tool_values(call))
            for audit in audit_events:
                self._insert_audit_event(audit)
            for event in outbox_events:
                self._insert_outbox(event)
            for event_id, payload_hash in processed_events or []:
                self._conn.execute(
                    "INSERT INTO agent_processed_events (event_id, run_id, payload_hash) "
                    "VALUES (%s, %s, %s) ON CONFLICT (event_id) DO NOTHING",
                    (event_id, run.run_id, payload_hash),
                )

    def request_run_cancel(
        self,
        run_id: str,
        outbox_event: OutboxRecord,
        audit_event: dict[str, object] | None = None,
    ) -> RunRecord | None:
        """Set cooperative cancel_requested and record the request atomically."""
        with self._conn.transaction():
            with self._conn.cursor(row_factory=dict_row) as cur:
                cur.execute(
                    f"SELECT {_RUN_SELECT} FROM agent_runs WHERE run_id = %s FOR UPDATE",
                    (run_id,),
                )
                row = cur.fetchone()
            if row is None:
                return None
            existing = _run_from_row(row)
            if existing.status in {"completed", "failed", "canceled"}:
                return existing
            if existing.cancel_requested:
                return existing
            timestamp = now_iso()
            updated = replace(existing, cancel_requested=True, updated_at=timestamp)
            self._conn.execute(
                "UPDATE agent_runs SET cancel_requested = TRUE, updated_at = %s "
                "WHERE run_id = %s",
                (_ts_required(timestamp), run_id),
            )
            self._insert_outbox(outbox_event)
            if audit_event is not None:
                self._insert_audit_event(audit_event)
            return updated

    def claim_due_run(
        self, worker_id: str, lease_seconds: int, now: str
    ) -> RunRecord | None:
        """Claim one due queued run or expired running lease safely."""
        lease_expires = _plus_seconds(now, lease_seconds)
        sql = (
            "WITH candidate AS ("
            " SELECT run_id FROM agent_runs"
            " WHERE ((status = 'queued' AND (next_attempt_at IS NULL "
            "         OR next_attempt_at <= %s::timestamptz))"
            "    OR (status = 'running' AND lease_expires_at IS NOT NULL "
            "        AND lease_expires_at < %s::timestamptz))"
            " ORDER BY created_at, run_id"
            " FOR UPDATE SKIP LOCKED LIMIT 1"
            ") "
            "UPDATE agent_runs r SET status = 'running', lease_owner = %s, "
            "lease_expires_at = %s::timestamptz, "
            "attempt_count = r.attempt_count + 1, "
            "started_at = COALESCE(r.started_at, %s::timestamptz), "
            "updated_at = %s::timestamptz "
            "FROM candidate c WHERE r.run_id = c.run_id "
            f"RETURNING {', '.join(f'r.{column}' for column in _RUN_COLS)}"
        )
        with self._conn.transaction(), self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                sql,
                (
                    _ts_required(now),
                    _ts_required(now),
                    worker_id,
                    _ts_required(lease_expires),
                    _ts_required(now),
                    _ts_required(now),
                ),
            )
            row = cur.fetchone()
        return _run_from_row(row) if row else None

    def claim_waiting_run(
        self, worker_id: str, lease_seconds: int, now: str
    ) -> RunRecord | None:
        """Claim one due waiting run for event polling (no attempt bump)."""
        lease_expires = _plus_seconds(now, lease_seconds)
        sql = (
            "WITH candidate AS ("
            " SELECT run_id FROM agent_runs"
            " WHERE status = 'waiting'"
            "   AND (lease_expires_at IS NULL OR lease_expires_at < %s::timestamptz)"
            "   AND (cancel_requested OR next_attempt_at IS NULL "
            "        OR next_attempt_at <= %s::timestamptz)"
            " ORDER BY updated_at, run_id"
            " FOR UPDATE SKIP LOCKED LIMIT 1"
            ") "
            "UPDATE agent_runs r SET lease_owner = %s, "
            "lease_expires_at = %s::timestamptz, updated_at = %s::timestamptz "
            "FROM candidate c WHERE r.run_id = c.run_id "
            f"RETURNING {', '.join(f'r.{column}' for column in _RUN_COLS)}"
        )
        with self._conn.transaction(), self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                sql,
                (
                    _ts_required(now),
                    _ts_required(now),
                    worker_id,
                    _ts_required(lease_expires),
                    _ts_required(now),
                ),
            )
            row = cur.fetchone()
        return _run_from_row(row) if row else None

    def list_run_steps(self, run_id: str) -> list[StepRecord]:
        """List persisted steps in sequence order."""
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"SELECT {', '.join(_STEP_COLS)} FROM run_steps "
                "WHERE run_id = %s ORDER BY sequence, step_id",
                (run_id,),
            )
            rows = cur.fetchall()
        return [_step_from_row(row) for row in rows]

    def list_tool_calls(self, run_id: str) -> list[ToolCallRecord]:
        """List persisted tool calls in sequence order."""
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"SELECT {', '.join(_TOOL_COLS)} FROM tool_calls "
                "WHERE run_id = %s ORDER BY sequence, call_id",
                (run_id,),
            )
            rows = cur.fetchall()
        return [_tool_from_row(row) for row in rows]

    def list_run_events(self, run_id: str) -> list[OutboxRecord]:
        """List outbox event rows aggregated for one run (ascending id)."""
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                f"SELECT {', '.join(_OUTBOX_COLS)} FROM outbox "
                "WHERE aggregate_type = 'run' AND aggregate_id = %s ORDER BY id",
                (run_id,),
            )
            rows = cur.fetchall()
        return [_outbox_from_row(row) for row in rows]

    def is_event_processed(self, event_id: str) -> bool:
        """Return whether an inbound event id was already applied."""
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM agent_processed_events WHERE event_id = %s",
                (event_id,),
            )
            return cur.fetchone() is not None

    def claim_due_outbox(
        self, worker_id: str, lease_seconds: int, now: str
    ) -> OutboxRecord | None:
        """Claim one due pending outbox row with a lease."""
        lease_expires = _plus_seconds(now, lease_seconds)
        sql = (
            "WITH candidate AS ("
            " SELECT id FROM outbox"
            " WHERE status = 'pending'"
            "   AND next_attempt_at <= %s::timestamptz"
            "   AND (lease_expires_at IS NULL OR lease_expires_at < %s::timestamptz)"
            " ORDER BY id"
            " FOR UPDATE SKIP LOCKED LIMIT 1"
            ") "
            "UPDATE outbox o SET lease_owner = %s, "
            "lease_expires_at = %s::timestamptz, "
            "attempts = o.attempts + 1 "
            "FROM candidate c WHERE o.id = c.id "
            f"RETURNING {', '.join(f'o.{column}' for column in _OUTBOX_COLS)}"
        )
        with self._conn.transaction(), self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                sql,
                (
                    _ts_required(now),
                    _ts_required(now),
                    worker_id,
                    _ts_required(lease_expires),
                ),
            )
            row = cur.fetchone()
        return _outbox_from_row(row) if row else None

    def mark_outbox_delivered(self, outbox_id: int, worker_id: str, now: str) -> None:
        """Mark one outbox row delivered (fenced by the current lease owner)."""
        with self._conn.transaction():
            self._conn.execute(
                "UPDATE outbox SET status = 'delivered', delivered_at = %s, "
                "lease_owner = NULL, lease_expires_at = NULL, last_error = NULL "
                "WHERE id = %s AND status = 'pending' AND lease_owner = %s",
                (_ts_required(now), outbox_id, worker_id),
            )

    def mark_outbox_retry(
        self,
        outbox_id: int,
        *,
        status: str,
        next_attempt_at: str,
        last_error: str,
        now: str,
        worker_id: str = "",
    ) -> None:
        """Record a bounded retry or terminal outbox failure."""
        del now
        with self._conn.transaction():
            self._conn.execute(
                "UPDATE outbox SET status = %s, next_attempt_at = %s, "
                "last_error = %s, lease_owner = NULL, lease_expires_at = NULL "
                "WHERE id = %s AND status = 'pending' "
                "AND (%s = '' OR lease_owner = %s)",
                (
                    status,
                    _ts_required(next_attempt_at),
                    last_error,
                    outbox_id,
                    worker_id,
                    worker_id,
                ),
            )

    def save_webhook(self, webhook: WebhookRecord) -> WebhookRecord:
        """Upsert one application webhook by (application_id, url)."""
        with self._conn.transaction(), self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "INSERT INTO application_webhooks (webhook_id, application_id, url, "
                "events, description, active, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (application_id, url) DO UPDATE SET "
                "events = EXCLUDED.events, description = EXCLUDED.description, "
                "active = EXCLUDED.active, updated_at = EXCLUDED.updated_at "
                "RETURNING webhook_id, application_id, url, events, description, "
                "active, created_at, updated_at",
                (
                    webhook.webhook_id,
                    webhook.application_id,
                    webhook.url,
                    _json_text(webhook.events),
                    webhook.description,
                    webhook.active,
                    _ts_required(webhook.created_at),
                    _ts_required(webhook.updated_at),
                ),
            )
            row = cur.fetchone()
        if row is None:
            raise RuntimeError("webhook upsert returned no row")
        return _webhook_from_row(row)

    def list_webhooks(self, application_id: str) -> list[WebhookRecord]:
        """List webhooks registered for one application."""
        with self._conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "SELECT webhook_id, application_id, url, events, description, "
                "active, created_at, updated_at FROM application_webhooks "
                "WHERE application_id = %s ORDER BY created_at, webhook_id",
                (application_id,),
            )
            rows = cur.fetchall()
        return [_webhook_from_row(row) for row in rows]

    def save_audit_event(self, record: dict[str, object]) -> None:
        """Persist one audit-event-v2 JSON document."""
        with self._conn.transaction():
            self._insert_audit_event(record)

    def list_audit_events(
        self, run_id: str | None = None, plan_id: str | None = None
    ) -> list[dict[str, object]]:
        """List audit-event-v2 records filtered by run/plan, oldest first."""
        clauses: list[str] = []
        params: list[object] = []
        if run_id is not None:
            clauses.append("run_id = %s")
            params.append(run_id)
        if plan_id is not None:
            clauses.append("plan_id = %s")
            params.append(plan_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._conn.cursor() as cur:
            cur.execute(
                f"SELECT record FROM audit_events {where} ORDER BY id", tuple(params)
            )
            rows = cur.fetchall()
        return [dict(row[0]) for row in rows if isinstance(row[0], dict)]

    def close(self) -> None:
        """Close the underlying connection."""
        self._conn.close()


class MemoryStore:
    """In-memory store for tests and runs without DATABASE_URL."""

    def __init__(self) -> None:
        self.plans: dict[str, Plan] = {}
        self.intents: dict[str, str] = {}
        self.records: list[AuditRecord] = []
        self.users: dict[str, Identity] = {}
        self.settings: dict[str, dict[str, object]] = {}
        self._lock = threading.RLock()
        self.sessions: dict[str, AgentSession] = {}
        self.runs: dict[str, RunRecord] = {}
        self._run_idempotency: dict[tuple[str, str], str] = {}
        self.steps: dict[tuple[str, str], StepRecord] = {}
        self.tool_calls: dict[str, ToolCallRecord] = {}
        self.outbox: list[OutboxRecord] = []
        self._outbox_keys: set[str] = set()
        self.processed_events: set[str] = set()
        self.webhooks: dict[str, WebhookRecord] = {}
        self.audit_events: list[dict[str, object]] = []
        self._next_outbox_id = 1

    def upsert_user(self, identity: Identity) -> None:
        self.users[identity.sub] = identity

    def get_settings(self, sub: str) -> dict[str, object]:
        return dict(self.settings.get(sub, {}))

    def save_settings(self, sub: str, settings: dict[str, object]) -> None:
        self.settings[sub] = dict(settings)

    def update_profile(self, sub: str, name: str | None, username: str | None) -> None:
        user = self.users.get(sub)
        if user is not None:
            self.users[sub] = Identity(
                sub=user.sub,
                email=user.email,
                name=name,
                preferred_username=username,
                roles=user.roles,
            )

    def dashboard_stats(self) -> dict[str, object]:
        verdicts: dict[str, int] = {}
        for plan in self.plans.values():
            result = str(plan.sage_evaluation["result"])
            verdicts[result] = verdicts.get(result, 0) + 1
        return {
            "total_plans": len(self.plans),
            "dispatched": sum(1 for p in self.plans.values() if p.sage_evaluation["result"] == "allow"),
            "audit_records": len(self.records),
            "verdicts": verdicts,
        }

    def save_plan(self, plan: Plan, intent: str, dispatched: bool) -> None:
        del dispatched
        self.plans[plan.plan_id] = plan
        self.intents[plan.plan_id] = intent

    def save_audit(self, record: AuditRecord) -> None:
        self.records.append(record)

    def list_audit(self) -> list[AuditRecord]:
        return list(reversed(self.records))

    def get_plan(self, plan_id: str) -> dict[str, object] | None:
        plan = self.plans.get(plan_id)
        if plan is None:
            return None
        return {
            "plan": plan.model_dump(exclude_none=True),
            "intent": self.intents.get(plan_id, ""),
            "sage_result": str(plan.sage_evaluation["result"]),
            "dispatched": plan.sage_evaluation["result"] == "allow",
        }

    # -- durable agent persistence --------------------------------------
    def create_session(self, session: AgentSession) -> AgentSession:
        with self._lock:
            self.sessions[session.session_id] = session
        return session

    def get_session(self, session_id: str) -> AgentSession | None:
        with self._lock:
            return self.sessions.get(session_id)

    def _append_outbox_locked(self, event: OutboxRecord) -> OutboxRecord | None:
        if event.idempotency_key in self._outbox_keys:
            return None
        stored = replace(
            event,
            id=self._next_outbox_id,
            next_attempt_at=event.next_attempt_at or now_iso(),
            created_at=event.created_at or now_iso(),
        )
        self._next_outbox_id += 1
        self._outbox_keys.add(stored.idempotency_key)
        self.outbox.append(stored)
        return stored

    def _save_step_locked(self, step: StepRecord) -> None:
        self.steps[(step.run_id, step.step_id)] = step

    def _save_tool_locked(self, call: ToolCallRecord) -> None:
        self.tool_calls[call.call_id] = call

    def create_run_idempotent(
        self,
        run: RunRecord,
        outbox_events: list[OutboxRecord],
        audit_events: list[dict[str, object]],
    ) -> tuple[RunRecord, bool]:
        with self._lock:
            if run.idempotency_key:
                key = (run.application_id, run.idempotency_key)
                existing_id = self._run_idempotency.get(key)
                if existing_id and existing_id in self.runs:
                    existing = self.runs[existing_id]
                    if existing.request_hash != run.request_hash:
                        raise IdempotencyConflictError(
                            "idempotency_key reused with a different run request"
                        )
                    return existing, False
            self.runs[run.run_id] = run
            if run.idempotency_key:
                self._run_idempotency[(run.application_id, run.idempotency_key)] = (
                    run.run_id
                )
            for event in outbox_events:
                self._append_outbox_locked(event)
            for audit in audit_events:
                self.audit_events.append(dict(audit))
            return run, True

    def get_run(self, run_id: str) -> RunRecord | None:
        with self._lock:
            return self.runs.get(run_id)

    def save_run_transition(
        self,
        run: RunRecord,
        steps: list[StepRecord],
        tool_calls: list[ToolCallRecord],
        audit_events: list[dict[str, object]],
        outbox_events: list[OutboxRecord],
        processed_events: list[tuple[str, str]] | None = None,
    ) -> None:
        with self._lock:
            existing = self.runs.get(run.run_id)
            if existing is None:
                raise KeyError(f"run not found: {run.run_id}")
            if existing.cancel_requested and not run.cancel_requested:
                run = replace(run, cancel_requested=True)
            self.runs[run.run_id] = run
            for step in steps:
                self._save_step_locked(step)
            for call in tool_calls:
                self._save_tool_locked(call)
            for audit in audit_events:
                self.audit_events.append(dict(audit))
            for event in outbox_events:
                self._append_outbox_locked(event)
            for event_id, payload_hash in processed_events or []:
                del payload_hash
                self.processed_events.add(event_id)

    def request_run_cancel(
        self,
        run_id: str,
        outbox_event: OutboxRecord,
        audit_event: dict[str, object] | None = None,
    ) -> RunRecord | None:
        with self._lock:
            existing = self.runs.get(run_id)
            if existing is None:
                return None
            if existing.status in {"completed", "failed", "canceled"}:
                return existing
            if existing.cancel_requested:
                return existing
            updated = replace(
                existing, cancel_requested=True, updated_at=now_iso()
            )
            self.runs[run_id] = updated
            self._append_outbox_locked(outbox_event)
            if audit_event is not None:
                self.audit_events.append(dict(audit_event))
            return updated

    def claim_due_run(
        self, worker_id: str, lease_seconds: int, now: str
    ) -> RunRecord | None:
        with self._lock:
            now_dt = _parse_time(now) or datetime.now(UTC)
            due: list[RunRecord] = []
            for run in self.runs.values():
                next_dt = _parse_time(run.next_attempt_at)
                lease_dt = _parse_time(run.lease_expires_at)
                queued_due = run.status == "queued" and (
                    next_dt is None or next_dt <= now_dt
                )
                expired_running = (
                    run.status == "running"
                    and lease_dt is not None
                    and lease_dt < now_dt
                )
                if queued_due or expired_running:
                    due.append(run)
            if not due:
                return None
            due.sort(key=lambda item: (item.created_at, item.run_id))
            chosen = due[0]
            updated = replace(
                chosen,
                status="running",
                lease_owner=worker_id,
                lease_expires_at=_plus_seconds(now, lease_seconds),
                attempt_count=chosen.attempt_count + 1,
                started_at=chosen.started_at or now,
                updated_at=now,
            )
            self.runs[chosen.run_id] = updated
            return updated

    def claim_waiting_run(
        self, worker_id: str, lease_seconds: int, now: str
    ) -> RunRecord | None:
        with self._lock:
            now_dt = _parse_time(now) or datetime.now(UTC)
            due: list[RunRecord] = []
            for run in self.runs.values():
                if run.status != "waiting":
                    continue
                lease_dt = _parse_time(run.lease_expires_at)
                next_dt = _parse_time(run.next_attempt_at)
                if lease_dt is not None and lease_dt >= now_dt:
                    continue
                if not run.cancel_requested and next_dt is not None and next_dt > now_dt:
                    continue
                due.append(run)
            if not due:
                return None
            due.sort(key=lambda item: (item.updated_at, item.run_id))
            chosen = due[0]
            updated = replace(
                chosen,
                lease_owner=worker_id,
                lease_expires_at=_plus_seconds(now, lease_seconds),
                updated_at=now,
            )
            self.runs[chosen.run_id] = updated
            return updated

    def list_run_steps(self, run_id: str) -> list[StepRecord]:
        with self._lock:
            return sorted(
                (step for (rid, _), step in self.steps.items() if rid == run_id),
                key=lambda item: (item.sequence, item.step_id),
            )

    def list_tool_calls(self, run_id: str) -> list[ToolCallRecord]:
        with self._lock:
            return sorted(
                (call for call in self.tool_calls.values() if call.run_id == run_id),
                key=lambda item: (item.sequence, item.call_id),
            )

    def list_run_events(self, run_id: str) -> list[OutboxRecord]:
        with self._lock:
            return sorted(
                (
                    event
                    for event in self.outbox
                    if event.aggregate_type == "run"
                    and event.aggregate_id == run_id
                ),
                key=lambda item: item.id,
            )

    def is_event_processed(self, event_id: str) -> bool:
        with self._lock:
            return event_id in self.processed_events

    def claim_due_outbox(
        self, worker_id: str, lease_seconds: int, now: str
    ) -> OutboxRecord | None:
        with self._lock:
            now_dt = _parse_time(now) or datetime.now(UTC)
            for index, event in enumerate(self.outbox):
                if event.status != "pending":
                    continue
                next_dt = _parse_time(event.next_attempt_at)
                lease_dt = _parse_time(event.lease_expires_at)
                if next_dt is not None and next_dt > now_dt:
                    continue
                if lease_dt is not None and lease_dt >= now_dt:
                    continue
                updated = replace(
                    event,
                    lease_owner=worker_id,
                    lease_expires_at=_plus_seconds(now, lease_seconds),
                    attempts=event.attempts + 1,
                )

                self.outbox[index] = updated
                return updated
            return None

    def mark_outbox_delivered(self, outbox_id: int, worker_id: str, now: str) -> None:
        with self._lock:
            for index, event in enumerate(self.outbox):
                if (
                    event.id == outbox_id
                    and event.status == "pending"
                    and event.lease_owner == worker_id
                ):
                    self.outbox[index] = replace(
                        event,
                        status="delivered",
                        delivered_at=now,
                        lease_owner=None,
                        lease_expires_at=None,
                        last_error=None,
                    )
                    return

    def mark_outbox_retry(
        self,
        outbox_id: int,
        *,
        status: str,
        next_attempt_at: str,
        last_error: str,
        now: str,
        worker_id: str = "",
    ) -> None:
        del now
        with self._lock:
            for index, event in enumerate(self.outbox):
                if (
                    event.id == outbox_id
                    and event.status == "pending"
                    and (not worker_id or event.lease_owner == worker_id)
                ):
                    self.outbox[index] = replace(
                        event,
                        status=status,
                        next_attempt_at=next_attempt_at,
                        last_error=last_error,
                        lease_owner=None,
                        lease_expires_at=None,
                    )
                    return

    def save_webhook(self, webhook: WebhookRecord) -> WebhookRecord:
        with self._lock:
            for index, existing in self.webhooks.items():
                if (
                    existing.application_id == webhook.application_id
                    and existing.url == webhook.url
                ):
                    updated = replace(
                        existing,
                        events=list(webhook.events),
                        description=webhook.description,
                        active=webhook.active,
                        updated_at=webhook.updated_at,
                    )
                    self.webhooks[index] = updated
                    return updated
            self.webhooks[webhook.webhook_id] = webhook
            return webhook

    def list_webhooks(self, application_id: str) -> list[WebhookRecord]:
        with self._lock:
            return sorted(
                (
                    item
                    for item in self.webhooks.values()
                    if item.application_id == application_id
                ),
                key=lambda item: (item.created_at, item.webhook_id),
            )

    def save_audit_event(self, record: dict[str, object]) -> None:
        with self._lock:
            self.audit_events.append(dict(record))

    def list_audit_events(
        self, run_id: str | None = None, plan_id: str | None = None
    ) -> list[dict[str, object]]:
        with self._lock:
            events = list(self.audit_events)
        if run_id is not None:
            events = [item for item in events if item.get("run_id") == run_id]
        if plan_id is not None:
            events = [item for item in events if item.get("plan_id") == plan_id]
        return events
