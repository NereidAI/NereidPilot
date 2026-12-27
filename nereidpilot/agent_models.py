# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Durable agent session/run/step/tool-call/outbox models (Wave 2).

The models in this module are the domain-neutral persistence and API shapes
for the generic Agent API. ``Pydantic`` request/response models validate the
northbound HTTP surface; frozen dataclasses are the storage boundary shared
by ``MemoryStore`` and ``PostgresStore``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

RunStatus = Literal[
    "queued",
    "running",
    "waiting",
    "dispatching",
    "completed",
    "failed",
    "canceled",
]

TERMINAL_RUN_STATUSES: frozenset[str] = frozenset({"completed", "failed", "canceled"})


def utcnow() -> datetime:
    """Return the current UTC timestamp (timezone-aware)."""
    return datetime.now(UTC)


def now_iso() -> str:
    """Return the current UTC timestamp as an RFC 3339 string."""
    return utcnow().isoformat()


def new_id(prefix: str) -> str:
    """Create a short unique identifier with a stable product prefix."""
    return f"{prefix}-{uuid4().hex[:16]}"


class SessionCreateRequest(BaseModel):
    """Inbound request for creating an application agent session."""

    application_id: str = Field(min_length=1)
    tenant_id: str = Field(default="default", min_length=1)
    correlation_id: str | None = None
    metadata: dict[str, object] = Field(default_factory=dict)


class RunCreateRequest(BaseModel):
    """Inbound request for starting one durable agent run.

    A caller supplies natural-language ``input`` or a structured
    ``work_request`` (or both). Optional client ``constraints`` are merged
    into the normalized work request; device ids are never authoritative.
    """

    model_config = ConfigDict(extra="forbid")

    application_id: str | None = None
    input: str | None = None
    work_request: dict[str, Any] | None = None
    idempotency_key: str | None = None
    correlation_id: str | None = None
    constraints: dict[str, Any] = Field(default_factory=dict)


class RunCancelRequest(BaseModel):
    """Optional cooperative-cancellation body."""

    reason: str = ""


class WebhookCreateRequest(BaseModel):
    """Register an application webhook endpoint (never stores secrets)."""

    url: str = Field(min_length=1)
    events: list[str] = Field(default_factory=list)
    description: str = ""


@dataclass(frozen=True)
class AgentSession:
    """Durable conversation/context boundary for one application."""

    session_id: str
    application_id: str
    tenant_id: str = "default"
    correlation_id: str = ""
    metadata: dict[str, object] = field(default_factory=dict)
    created_by: str = ""
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, object]:
        """Serialize the session for the generic API."""
        return {
            "session_id": self.session_id,
            "application_id": self.application_id,
            "tenant_id": self.tenant_id,
            "correlation_id": self.correlation_id,
            "metadata": dict(self.metadata),
            "created_by": self.created_by,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class RunRecord:
    """Durable agent run state and recovery metadata."""

    run_id: str
    session_id: str
    application_id: str
    tenant_id: str = "default"
    idempotency_key: str = ""
    request_hash: str = ""
    correlation_id: str = ""
    trigger_kind: str = "api"
    status: str = "queued"
    input_text: str = ""
    work_request: dict[str, object] = field(default_factory=dict)
    constraints: dict[str, object] = field(default_factory=dict)
    normalized_input: dict[str, object] = field(default_factory=dict)
    plan_id: str = ""
    plan_ids: list[str] = field(default_factory=list)
    decision_id: str = ""
    decision_version: int | None = None
    sage_result: str = ""
    trace_ref: str = ""
    report: dict[str, object] | None = None
    result_code: str = ""
    error_code: str | None = None
    error_detail: str | None = None
    lease_owner: str | None = None
    lease_expires_at: str | None = None
    attempt_count: int = 0
    max_attempts: int = 3
    next_attempt_at: str | None = None
    cancel_requested: bool = False
    dispatch_refs: list[dict[str, object]] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    started_at: str | None = None
    completed_at: str | None = None

    def correlation(self) -> dict[str, str]:
        """Return the stable correlation id set for this run."""
        correlation = _string_map(self.work_request.get("correlation"))
        defaults = {
            "session_id": self.session_id,
            "run_id": self.run_id,
            "work_request_id": "",
            "work_set_id": "",
            "job_id": "",
            "mission_id": "",
            "plan_id": self.plan_id,
            "correlation_id": self.correlation_id,
        }
        for key, value in defaults.items():
            if not correlation.get(key):
                correlation[key] = value
        return correlation

    def to_dict(self) -> dict[str, object]:
        """Serialize core run fields for API responses."""
        return {
            "run_id": self.run_id,
            "session_id": self.session_id,
            "application_id": self.application_id,
            "tenant_id": self.tenant_id,
            "idempotency_key": self.idempotency_key,
            "correlation_id": self.correlation_id,
            "trigger": self.trigger_kind,
            "status": self.status,
            "input": self.input_text,
            "work_request": dict(self.work_request),
            "constraints": dict(self.constraints),
            "plan_id": self.plan_id,
            "plan_ids": list(self.plan_ids),
            "decision_id": self.decision_id,
            "decision_version": self.decision_version,
            "sage_result": self.sage_result,
            "trace_ref": self.trace_ref,
            "report": self.report,
            "result_code": self.result_code,
            "error_code": self.error_code,
            "error_detail": self.error_detail,
            "cancel_requested": self.cancel_requested,
            "attempt_count": self.attempt_count,
            "max_attempts": self.max_attempts,
            "dispatch_refs": list(self.dispatch_refs),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
        }


@dataclass(frozen=True)
class StepRecord:
    """Persisted outcome of one Plan/Mission step in a run."""

    run_id: str
    step_id: str
    plan_id: str = ""
    sequence: int = 0
    tool: str = ""
    capability: str = ""
    device_id: str = ""
    args: dict[str, object] = field(default_factory=dict)
    canonical_hash: str = ""
    risk: str = ""
    decision_id: str = ""
    decision_version: int | None = None
    status: str = "pending"
    attempts: int = 0
    result: dict[str, object] | None = None
    error_code: str | None = None
    error_detail: str | None = None
    wire_reference: dict[str, object] | None = None
    artifact_refs: list[dict[str, object]] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    started_at: str | None = None
    completed_at: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialize one step with ``[]`` for empty artifact collections."""
        return {
            "step_id": self.step_id,
            "plan_id": self.plan_id,
            "sequence": self.sequence,
            "tool": self.tool,
            "capability": self.capability,
            "device_id": self.device_id,
            "args": dict(self.args),
            "canonical_hash": self.canonical_hash,
            "risk": self.risk,
            "decision_id": self.decision_id,
            "decision_version": self.decision_version,
            "status": self.status,
            "attempts": self.attempts,
            "result": self.result,
            "error_code": self.error_code,
            "error_detail": self.error_detail,
            "wire_reference": self.wire_reference,
            "artifact_refs": list(self.artifact_refs),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
        }


@dataclass(frozen=True)
class ToolCallRecord:
    """Audited tool-call record with capability/hash/risk/decision fields."""

    call_id: str
    run_id: str
    plan_id: str = ""
    step_id: str = ""
    sequence: int = 0
    tool: str = ""
    capability: str = ""
    device_id: str = ""
    args: dict[str, object] = field(default_factory=dict)
    canonical_hash: str = ""
    risk: str = ""
    catalog_version: str = ""
    mission_version: str = ""
    decision_id: str = ""
    decision_version: int | None = None
    token_present: bool = False
    grant_id: str = ""
    status: str = "pending"
    attempts: int = 0
    result: dict[str, object] | None = None
    error_code: str | None = None
    error_detail: str | None = None
    wire_reference: dict[str, object] | None = None
    artifact_refs: list[dict[str, object]] = field(default_factory=list)
    correlation: dict[str, str] = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""
    started_at: str | None = None
    completed_at: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialize one tool call for generic reports and API output."""
        return {
            "call_id": self.call_id,
            "step_id": self.step_id,
            "plan_id": self.plan_id,
            "sequence": self.sequence,
            "tool": self.tool,
            "capability": self.capability,
            "device_id": self.device_id,
            "args": dict(self.args),
            "canonical_hash": self.canonical_hash,
            "risk": self.risk,
            "catalog_version": self.catalog_version,
            "mission_version": self.mission_version,
            "decision_id": self.decision_id,
            "decision_version": self.decision_version,
            "token_present": self.token_present,
            "grant_id": self.grant_id,
            "status": self.status,
            "attempts": self.attempts,
            "result": self.result,
            "error_code": self.error_code,
            "error_detail": self.error_detail,
            "wire_reference": self.wire_reference,
            "artifact_refs": list(self.artifact_refs),
            "correlation": dict(self.correlation),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
        }


@dataclass(frozen=True)
class OutboxRecord:
    """Transactional outbox row for events, webhooks and dispatch effects."""

    aggregate_type: str
    aggregate_id: str
    event_type: str
    payload: dict[str, object]
    idempotency_key: str
    id: int = 0
    status: str = "pending"
    attempts: int = 0
    max_attempts: int = 5
    next_attempt_at: str | None = None
    lease_owner: str | None = None
    lease_expires_at: str | None = None
    last_error: str | None = None
    created_at: str = ""
    delivered_at: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialize an outbox row as a run event for the events API."""
        event_id = str(self.payload.get("event_id") or f"evt-{self.id}")
        return {
            "event_id": event_id,
            "event_type": self.event_type,
            "occurred_at": str(self.payload.get("occurred_at") or self.created_at),
            "aggregate_type": self.aggregate_type,
            "aggregate_id": self.aggregate_id,
            "correlation": self.payload.get("correlation", {}),
            "payload": dict(self.payload),
            "delivered": self.status == "delivered",
            "attempts": self.attempts,
            "created_at": self.created_at,
            "delivered_at": self.delivered_at,
        }


@dataclass(frozen=True)
class WebhookRecord:
    """An application webhook subscription (URL and event filter only)."""

    webhook_id: str
    application_id: str
    url: str
    events: list[str] = field(default_factory=list)
    description: str = ""
    active: bool = True
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, object]:
        """Serialize a webhook registration."""
        return {
            "webhook_id": self.webhook_id,
            "application_id": self.application_id,
            "url": self.url,
            "events": list(self.events),
            "description": self.description,
            "active": self.active,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def _string_map(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {str(key): str(value) for key, value in raw.items() if value is not None}
