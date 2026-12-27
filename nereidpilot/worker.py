# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Durable agent worker: claim runs/outbox, plan, gate, dispatch, finish.

PostgreSQL is the queue (no Kafka/Celery/Redis). Runs and outbox rows are
claimed with leases and ``FOR UPDATE SKIP LOCKED`` in ``PostgresStore``;
expired leases are reclaimed on restart. All state transitions are
persisted atomically together with emitted outbox events and audit-v2
records. Edge events are applied idempotently by ``event_id``.

Run as a process with ``python -m nereidpilot.worker`` (loop) or drive one
step at a time in tests via ``AgentWorker.process_once()``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx

from .agent_models import (
    TERMINAL_RUN_STATUSES,
    OutboxRecord,
    RunRecord,
    StepRecord,
    ToolCallRecord,
    new_id,
    now_iso,
)
from .audit import build_audit_event
from .config import load_predictors
from .dispatch import (
    HttpLinkDispatcher,
    MockLinkDispatcher,
    build_delivery_envelope,
)
from .fleet import FakeFleetClient, FleetAllocationError, HttpFleetClient
from .grounding import (
    Discovery,
    GroundingError,
    GroundingService,
    capability_request_items,
    ground_step,
)
from .plan import Plan
from .planner import create_plan
from .predictor import PredictorClient
from .references import sanitize_artifact_refs
from .report import build_run_report
from .sage import FakeSageClient, HttpSageClient
from .store import AgentStore, PostgresStore


class RunFailedError(RuntimeError):
    """A terminal run-stage failure with a stable error code."""

    def __init__(
        self,
        code: str,
        detail: str,
        *,
        refs: dict[str, object] | None = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.refs = dict(refs) if refs else {}


def _parse_time(value: str | None) -> datetime:
    if value:
        try:
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return parsed.astimezone(UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


def _iso(value: str | None) -> str:
    return _parse_time(value).isoformat()


def _next_at(base: str, seconds: float) -> str:
    return (_parse_time(base) + timedelta(seconds=seconds)).isoformat()


def _hash_payload(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _event_payload(
    *,
    event_id: str,
    event_type: str,
    occurred_at: str,
    tenant_id: str,
    correlation: dict[str, str],
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "event_version": "nereid.event/v1",
        "event_id": event_id,
        "event_type": event_type,
        "occurred_at": occurred_at,
        "source": {"product": "nereidpilot", "device_id": "", "edge_id": ""},
        "tenant_id": tenant_id or "default",
        "correlation": dict(correlation),
        "result": None,
        "error": None,
        "artifact_refs": [],
    }
    if extra:
        payload.update(extra)
    return payload


def _run_event(
    run: RunRecord,
    event_type: str,
    *,
    now: str,
    extra: dict[str, object] | None = None,
) -> OutboxRecord:
    event_id = new_id("evt")
    merged_extra: dict[str, object] = {
        "application_id": run.application_id,
        "session_id": run.session_id,
    }
    if extra:
        merged_extra.update(extra)
    payload = _event_payload(
        event_id=event_id,
        event_type=event_type,
        occurred_at=now,
        tenant_id=run.tenant_id,
        correlation=run.correlation(),
        extra=merged_extra,
    )
    return OutboxRecord(
        aggregate_type="run",
        aggregate_id=run.run_id,
        event_type=event_type,
        payload=payload,
        idempotency_key=f"event:{run.run_id}:{event_type}:{event_id}",
        created_at=now,
        next_attempt_at=now,
    )


def build_worker_from_env(store: AgentStore | None = None) -> AgentWorker:
    """Build an ``AgentWorker`` from environment variables with safe fakes."""
    active_store: AgentStore
    if store is not None:
        active_store = store
    else:
        database_url = os.environ.get("DATABASE_URL", "").strip()
        if not database_url:
            raise SystemExit("DATABASE_URL is not set; refusing to start worker")
        active_store = PostgresStore(database_url)

    sage_base = os.environ.get("SAGE_BASE_URL", "").strip()
    sage_decision = os.environ.get("SAGE_DECISION_ID", "").strip()
    sage = (
        HttpSageClient(sage_base, sage_decision)
        if sage_base and sage_decision
        else FakeSageClient()
    )

    link_base = os.environ.get("LINK_BASE_URL", "").strip()
    link_tenant = os.environ.get("LINK_TENANT", "").strip()
    link = (
        HttpLinkDispatcher(
            link_base,
            link_tenant,
            os.environ.get("LINK_SERVICE_TOKEN", ""),
            client_id=os.environ.get("LINK_CLIENT_ID", ""),
            client_secret=os.environ.get("LINK_CLIENT_SECRET", ""),
        )
        if link_base and link_tenant
        else MockLinkDispatcher()
    )

    fleet_base = os.environ.get("FLEET_BASE_URL", "").strip()
    fleet = (
        HttpFleetClient(
            fleet_base,
            os.environ.get("FLEET_TENANT_ID", link_tenant or "default"),
            os.environ.get("FLEET_SERVICE_TOKEN", ""),
        )
        if fleet_base
        else FakeFleetClient()
    )

    predictors = load_predictors()
    predictor_client = PredictorClient(predictors[0]) if predictors else None
    return AgentWorker(
        store=active_store,
        sage=sage,
        link=link,
        fleet=fleet,
        predictor_client_factory=lambda _run: predictor_client,
        gateway_id=os.environ.get("LINK_GATEWAY_ID", "").strip(),
        operator_token=os.environ.get("LINK_OPERATOR_TOKEN", ""),
        webhook_signing_secret=os.environ.get("PILOT_WEBHOOK_SIGNING_SECRET", ""),
        lease_seconds=int(os.environ.get("PILOT_WORKER_LEASE_SECONDS", "60")),
        poll_interval_seconds=float(
            os.environ.get("PILOT_WORKER_POLL_SECONDS", "5")
        ),
        max_backoff_seconds=float(
            os.environ.get("PILOT_WORKER_MAX_BACKOFF_SECONDS", "300")
        ),
    )


class AgentWorker:
    """One small durable worker loop over the Postgres/Memory store."""

    def __init__(
        self,
        *,
        store: AgentStore,
        sage: object,
        link: object,
        fleet: object | None = None,
        predictor_client_factory: Callable[[RunRecord], PredictorClient | None]
        | None = None,
        gateway_id: str = "",
        operator_token: str = "",
        webhook_signing_secret: str = "",
        webhook_client: httpx.Client | None = None,
        worker_id: str | None = None,
        lease_seconds: int = 60,
        poll_interval_seconds: float = 5.0,
        max_backoff_seconds: float = 300.0,
    ) -> None:
        self.store = store
        self.sage = sage
        self.link = link
        self.fleet = fleet
        self.grounding = GroundingService(fleet=fleet, link=link)
        self.predictor_client_factory = predictor_client_factory
        self.gateway_id = gateway_id
        self.operator_token = operator_token
        self.webhook_signing_secret = webhook_signing_secret
        self.webhook_client = webhook_client or httpx.Client(timeout=10.0)
        self.worker_id = worker_id or f"worker-{uuid4().hex[:12]}"
        self.lease_seconds = lease_seconds
        self.poll_interval_seconds = poll_interval_seconds
        self.max_backoff_seconds = max_backoff_seconds

    # -- public loop -----------------------------------------------------
    def process_once(self, now: str | None = None) -> bool:
        """Process at most one outbox delivery and one run action."""
        stamp = now or now_iso()
        handled = self.process_outbox(stamp)
        run_handled = self.process_run(stamp)
        return handled or run_handled

    def process_outbox(self, now: str | None = None) -> bool:
        """Claim and deliver one due outbox row with bounded retry."""
        stamp = now or now_iso()
        event = self.store.claim_due_outbox(
            self.worker_id, self.lease_seconds, stamp
        )
        if event is None:
            return False
        try:
            self._deliver_outbox_event(event)
        except Exception as exc:  # noqa: BLE001 - outbox retries bounded
            if event.attempts >= event.max_attempts:
                self.store.mark_outbox_retry(
                    event.id,
                    status="dead",
                    next_attempt_at=stamp,
                    last_error=f"{type(exc).__name__}: {exc}",
                    now=stamp,
                    worker_id=self.worker_id,
                )
            else:
                delay = min(
                    float(2**event.attempts), self.max_backoff_seconds
                )
                self.store.mark_outbox_retry(
                    event.id,
                    status="pending",
                    next_attempt_at=_next_at(stamp, delay),
                    last_error=f"{type(exc).__name__}: {exc}",
                    now=stamp,
                    worker_id=self.worker_id,
                )
            return True
        self.store.mark_outbox_delivered(event.id, self.worker_id, stamp)
        return True

    def process_run(self, now: str | None = None) -> bool:
        """Claim and advance one due/waiting run by one state transition."""
        stamp = now or now_iso()
        claimed = self.store.claim_due_run(
            self.worker_id, self.lease_seconds, stamp
        )
        waiting_claim = False
        if claimed is None:
            claimed = self.store.claim_waiting_run(
                self.worker_id, self.lease_seconds, stamp
            )
            waiting_claim = claimed is not None
        if claimed is None:
            return False
        try:
            if claimed.cancel_requested:
                self._cancel_run(claimed, stamp)
            elif claimed.attempt_count > claimed.max_attempts and not waiting_claim:
                self._finish_failure(
                    claimed,
                    stamp,
                    error_code="max_attempts_exceeded",
                    error_detail="worker attempt budget exhausted",
                    result_code="failed",
                )
            elif waiting_claim or claimed.status == "waiting":
                self._poll_waiting(claimed, stamp)
            else:
                self._run_claimed(claimed, stamp)
        except RunFailedError as exc:
            run_now = self.store.get_run(claimed.run_id) or claimed
            self._finish_failure(
                run_now,
                stamp,
                error_code=exc.code,
                error_detail=exc.detail,
                result_code="failed",
            )
        except Exception as exc:  # noqa: BLE001 - recover with bounded retry
            run_now = self.store.get_run(claimed.run_id) or claimed
            self._retry_or_fail(
                run_now,
                stamp,
                f"{type(exc).__name__}: {exc}",
            )
        return True

    def run_forever(self, *, max_iterations: int | None = None) -> None:
        """Blocking loop for the process entrypoint (bounded if requested)."""
        iterations = 0
        while max_iterations is None or iterations < max_iterations:
            handled = self.process_once()
            iterations += 1
            if not handled:
                time.sleep(1.0)

    # -- run state machine ----------------------------------------------
    def _run_claimed(self, run: RunRecord, now: str) -> None:
        steps = self.store.list_run_steps(run.run_id)
        tool_calls = self.store.list_tool_calls(run.run_id)
        if not steps:
            self._plan_run(run, now)
            return
        if not run.plan_id:
            raise RunFailedError("missing_plan", "persisted steps have no plan_id")
        if run.sage_result != "allow":
            raise RunFailedError(
                "sage_not_allowed",
                f"Sage verdict {run.sage_result!r} does not allow dispatch",
            )
        if run.dispatch_refs:
            # Dispatch already recorded before a crash: move to waiting.
            waiting = replace(
                run,
                status="waiting",
                lease_owner=None,
                lease_expires_at=None,
                next_attempt_at=now,
                updated_at=now,
            )
            self.store.save_run_transition(
                waiting, steps, tool_calls, [], [], []
            )
            self._poll_waiting(waiting, now)
            return
        self._dispatch_run(run, steps, tool_calls, now)

    def _plan_run(self, run: RunRecord, now: str) -> None:
        discovery = self.grounding.discover(
            run.tenant_id, run.constraints
        )
        work_request = dict(run.work_request)
        if "confirmation_token" in work_request:
            work_request["confirmation_token_present"] = bool(
                work_request.get("confirmation_token")
            )
            work_request.pop("confirmation_token", None)
        correlation = run.correlation()
        allocation: dict[str, Any] | None = None
        items = capability_request_items(work_request)
        if items and self.fleet is not None:
            try:
                allocation, fleet_refs = self._allocate_for_run(run, items, now)
            except RunFailedError as exc:
                failed = replace(
                    run,
                    work_request=(
                        {**work_request, "fleet": exc.refs}
                        if exc.refs
                        else work_request
                    ),
                )
                self._finish_failure(
                    failed,
                    now,
                    error_code=exc.code,
                    error_detail=exc.detail,
                    result_code="failed",
                )
                return
            if fleet_refs:
                work_request["fleet"] = fleet_refs
                assignment = fleet_refs.get("assignment")
                assignment_map = (
                    assignment if isinstance(assignment, dict) else {}
                )
                for key, value in (
                    ("work_request_id", fleet_refs.get("work_request_id")),
                    ("work_set_id", assignment_map.get("work_set_id")),
                    ("job_id", assignment_map.get("job_id")),
                    ("mission_id", assignment_map.get("mission_id")),
                ):
                    if value:
                        correlation[key] = str(value)
                work_request["correlation"] = correlation
        predictor = (
            self.predictor_client_factory(run)
            if self.predictor_client_factory is not None
            else None
        )
        raw_confirmation_token = (
            run.constraints.get("confirmation_token")
            or work_request.get("confirmation_token")
        )
        confirmation_token = str(raw_confirmation_token or "")
        if not confirmation_token and bool(
            run.constraints.get("confirmation_token_present")
            or work_request.get("confirmation_token_present")
        ):
            confirmation_token = "present"
        try:
            plan = create_plan(
                run.input_text or "describe fleet",
                self.sage,  # type: ignore[arg-type]
                [],
                predictor,
                confirmation_token=confirmation_token or None,
                discovery=discovery,
                work_request=work_request or None,
                correlation=correlation,
                tenant_id=run.tenant_id,
                allocation=allocation,
            )
        except GroundingError as exc:
            raise RunFailedError("grounding_failed", str(exc)) from exc
        evaluation = plan.sage_evaluation
        result = str(evaluation["result"])
        decision_id = str(evaluation["decision_id"])
        decision_version = int(str(evaluation["version"]))
        trace_ref = str(evaluation.get("trace_ref") or "")
        grounded_steps = self._ground_plan_steps(plan, discovery)
        steps: list[StepRecord] = []
        calls: list[ToolCallRecord] = []
        correlation = {
            **correlation,
            "plan_id": plan.plan_id,
        }
        token_present = bool(confirmation_token)
        for index, (plan_step, grounded) in enumerate(
            zip(plan.steps, grounded_steps, strict=True), start=1
        ):
            step_status = "planned" if result == "allow" else "skipped"
            steps.append(
                StepRecord(
                    run_id=run.run_id,
                    step_id=plan_step.step_id,
                    plan_id=plan.plan_id,
                    sequence=index,
                    tool=plan_step.tool,
                    capability=grounded.capability,
                    device_id=grounded.device_id,
                    args=dict(plan_step.args),
                    canonical_hash=grounded.canonical_hash,
                    risk=grounded.risk,
                    decision_id=decision_id,
                    decision_version=decision_version,
                    status=step_status,
                    created_at=now,
                    updated_at=now,
                )
            )
            calls.append(
                ToolCallRecord(
                    call_id=f"call-{run.run_id}-{index}",
                    run_id=run.run_id,
                    plan_id=plan.plan_id,
                    step_id=plan_step.step_id,
                    sequence=index,
                    tool=plan_step.tool,
                    capability=grounded.capability,
                    device_id=grounded.device_id,
                    args=dict(plan_step.args),
                    canonical_hash=grounded.canonical_hash,
                    risk=grounded.risk,
                    catalog_version=grounded.catalog_version,
                    mission_version="",
                    decision_id=decision_id,
                    decision_version=decision_version,
                    token_present=token_present,
                    status=step_status,
                    correlation=correlation,
                    created_at=now,
                    updated_at=now,
                )
            )
        plan_ids = [plan.plan_id]
        audit_events = [
            build_audit_event(
                correlation=correlation,
                tenant_id=run.tenant_id,
                run_id=run.run_id,
                plan_id=plan.plan_id,
                tool="",
                capability="",
                risk="write"
                if any(not step.read_only for step in plan.steps)
                else "read",
                decision_id=decision_id,
                decision_version=decision_version,
                token_present=token_present,
                result=f"sage:{result}",
                timestamp=now,
            )
        ]
        for plan_step, call in zip(plan.steps, calls, strict=True):
            audit_events.append(
                build_audit_event(
                    correlation=correlation,
                    tenant_id=run.tenant_id,
                    run_id=run.run_id,
                    plan_id=plan.plan_id,
                    step_id=plan_step.step_id,
                    device_id=call.device_id,
                    tool=call.tool,
                    capability=call.capability,
                    canonical_hash=call.canonical_hash,
                    risk=call.risk or "read",
                    catalog_version=call.catalog_version,
                    decision_id=decision_id,
                    decision_version=decision_version,
                    token_present=token_present,
                    result="planned" if result == "allow" else f"held:{result}",
                    timestamp=now,
                )
            )
        outbox = [
            _run_event(
                run,
                "run.plan.created",
                now=now,
                extra={"plan_id": plan.plan_id, "sage_result": result},
            )
        ]
        updated = replace(
            run,
            work_request=work_request,
            normalized_input={
                "input": run.input_text,
                "work_request": work_request,
                "constraints": {
                    key: value
                    for key, value in run.constraints.items()
                    if key not in {"confirmation_token", "token", "api_key"}
                },
                "correlation": correlation,
                "plan": plan.model_dump(exclude_none=True),
            },
            plan_id=plan.plan_id,
            plan_ids=plan_ids,
            decision_id=decision_id,
            decision_version=decision_version,
            sage_result=result,
            trace_ref=trace_ref,
            updated_at=now,
            lease_owner=None,
            lease_expires_at=None,
        )
        latest = self.store.get_run(run.run_id)
        if latest is not None and latest.cancel_requested and not latest.status in TERMINAL_RUN_STATUSES:
            canceled, canceled_steps, canceled_calls, cancel_outbox = self._cancel_transition(
                replace(updated, cancel_requested=True), steps, calls, now
            )
            self.store.save_run_transition(
                canceled,
                canceled_steps,
                canceled_calls,
                self._result_audit(canceled, canceled_steps, canceled_calls, now),
                cancel_outbox,
            )
            return
        if result != "allow":
            error_code = (
                "sage_confirm_required"
                if result == "confirm_required"
                else "sage_deny"
            )
            detail = (
                "Sage requires interactive confirmation"
                if result == "confirm_required"
                else "Sage denied the Plan"
            )
            updated = replace(
                updated,
                status="failed",
                result_code=f"held:{result}",
                error_code=error_code,
                error_detail=detail,
                completed_at=now,
                report=build_run_report(
                    updated,
                    steps,
                    calls,
                    status="failed",
                    result_code=f"held:{result}",
                    error_code=error_code,
                    error_detail=detail,
                    generated_at=now,
                ),
            )
            outbox.append(
                _run_event(
                    updated,
                    "run.failed",
                    now=now,
                    extra={
                        "error": {"code": error_code, "message": detail},
                        "result": {"sage_result": result},
                    },
                )
            )
            self.store.save_run_transition(
                updated, steps, calls, audit_events, outbox
            )
            return
        self.store.save_run_transition(
            updated, steps, calls, audit_events, outbox
        )
        self._dispatch_run(updated, steps, calls, now)

    def _allocate_for_run(
        self,
        run: RunRecord,
        items: list[dict[str, Any]],
        now: str,
    ) -> tuple[dict[str, Any] | None, dict[str, object]]:
        """Create a Fleet WorkRequest and consume Fleet allocation."""
        if self.fleet is None:
            return None, {}
        required = sorted(
            {str(item["capability"]) for item in items if item.get("capability")}
        )
        refs: dict[str, object] = {}
        create_work_request = getattr(self.fleet, "create_work_request", None)
        work_request_id = ""
        if callable(create_work_request):
            raw_desired = run.work_request.get("desired")
            desired_payload = (
                dict(raw_desired) if isinstance(raw_desired, dict) else {}
            )
            try:
                created = create_work_request(
                    {
                        "tenant_id": run.tenant_id,
                        "application_id": run.application_id,
                        "intent_summary": run.input_text,
                        "desired": desired_payload,
                        "constraints": dict(run.constraints),
                        "correlation": run.correlation(),
                    },
                    idempotency_key=f"run:{run.run_id}:work-request",
                    correlation_id=run.correlation_id,
                )
            except Exception as exc:
                raise RunFailedError(
                    "fleet_work_request_failed", str(exc)
                ) from exc
            if isinstance(created, dict):
                work_request_id = str(created.get("id") or "")
                refs["work_request_id"] = work_request_id
        plan_allocation = getattr(self.fleet, "plan_allocation", None)
        if not callable(plan_allocation):
            return None, refs
        constraints = run.constraints
        desired = run.work_request.get("desired")
        desired_map = desired if isinstance(desired, dict) else {}
        request: dict[str, Any] = {
            "tenant_id": run.tenant_id,
            "work_request_id": work_request_id,
            "assignment_id": f"assignment-{run.run_id}",
            "required_capabilities": required,
            "correlation": run.correlation(),
        }
        zone = str(
            desired_map.get("zone")
            or constraints.get("zone")
            or constraints.get("location")
            or ""
        )
        if zone:
            request["zone"] = zone
        min_battery = constraints.get("min_battery_pct")
        if isinstance(min_battery, (int, float)) and not isinstance(min_battery, bool):
            request["min_battery_pct"] = int(min_battery)
        try:
            assignment = plan_allocation(
                request, correlation_id=run.correlation_id
            )
        except FleetAllocationError as exc:
            if exc.assignment:
                refs["assignment"] = dict(exc.assignment)
                refs["assignment_id"] = str(exc.assignment.get("id") or "")
                refs["selected_device_id"] = str(
                    exc.assignment.get("selected_device_id") or ""
                )
                refs["allocator_version"] = str(
                    exc.assignment.get("allocator_version") or ""
                )
            raise RunFailedError(
                "allocation_failed",
                "Fleet found no eligible device",
                refs=refs,
            ) from exc
        except Exception as exc:
            raise RunFailedError(
                "allocation_failed", str(exc), refs=refs
            ) from exc
        if isinstance(assignment, dict):
            refs["assignment_id"] = str(assignment.get("id") or "")
            refs["selected_device_id"] = str(
                assignment.get("selected_device_id") or ""
            )
            refs["allocator_version"] = str(
                assignment.get("allocator_version") or ""
            )
            refs["assignment"] = dict(assignment)
            return assignment, refs
        return None, refs

    @staticmethod
    def _ground_plan_steps(plan: Plan, discovery: Discovery) -> list[Any]:
        try:
            return [
                ground_step(step, discovery) for step in plan.steps
            ]
        except GroundingError as exc:
            raise RunFailedError("grounding_failed", str(exc)) from exc

    def _dispatch_run(
        self,
        run: RunRecord,
        steps: list[StepRecord],
        calls: list[ToolCallRecord],
        now: str,
    ) -> None:
        raw_plan_payload = run.normalized_input.get("plan")
        plan_payload = (
            dict(raw_plan_payload) if isinstance(raw_plan_payload, dict) else {}
        )
        if not plan_payload:
            plan_payload = self._reconstruct_plan_payload(run, steps)
        plan = Plan.model_validate(plan_payload)
        target_device = next(
            (step.device_id for step in steps if step.device_id), ""
        )
        correlation = run.correlation()
        idempotency_key = f"run:{run.run_id}:plan:{plan.plan_id}:agent.plan"
        refs: dict[str, object] = {
            "idempotency_key": idempotency_key,
            "correlation": correlation,
        }
        dispatch_status = "QUEUED"
        operation_result: dict[str, object] | None = None
        invoke_delivery = getattr(self.link, "invoke_delivery", None)
        command_dispatch = getattr(self.link, "dispatch", None)
        if target_device and self.gateway_id and callable(invoke_delivery):
            envelope = build_delivery_envelope(
                operation="agent.plan",
                payload=plan.model_dump(exclude_none=True),
                tenant_id=run.tenant_id,
                gateway_id=self.gateway_id,
                device_id=target_device,
                correlation=correlation,
                idempotency_key=idempotency_key,
                cloud_decision_ref=f"{run.decision_id}:v{run.decision_version}",
            )
            result = invoke_delivery(
                self.gateway_id,
                envelope,
                auth_token=self.operator_token,
            )
            refs.update(
                {
                    "kind": "delivery",
                    "operation": "agent.plan",
                    "task_id": str(getattr(result, "task_id", "")),
                    "status": str(getattr(result, "status", "")),
                    "message_id": envelope.get("message_id", ""),
                }
            )
            dispatch_status = str(getattr(result, "status", "") or "QUEUED")
            raw_result = getattr(result, "result", None)
            if isinstance(raw_result, dict):
                operation_result = raw_result
        elif callable(command_dispatch):
            result = command_dispatch(
                plan,
                idempotency_key=idempotency_key,
                correlation=correlation,
            )
            refs.update(
                {
                    "kind": "command_task",
                    "command_id": str(getattr(result, "command_id", "")),
                    "status": str(getattr(result, "status", "")),
                }
            )
            dispatch_status = str(getattr(result, "status", "") or "QUEUED")
        else:
            raise RunFailedError(
                "link_unavailable", "Link dispatcher has no dispatch method"
            )
        refs["dispatched_at"] = now
        updated_steps = [
            replace(
                step,
                status="dispatched",
                attempts=step.attempts + 1,
                started_at=step.started_at or now,
                updated_at=now,
            )
            if step.status == "planned"
            else step
            for step in steps
        ]
        updated_calls = [
            replace(
                call,
                status="dispatched",
                attempts=call.attempts + 1,
                started_at=call.started_at or now,
                updated_at=now,
            )
            if call.status == "planned"
            else call
            for call in calls
        ]
        audit_events = [
            build_audit_event(
                correlation=correlation,
                tenant_id=run.tenant_id,
                run_id=run.run_id,
                plan_id=plan.plan_id,
                step_id=call.step_id,
                device_id=call.device_id,
                tool=call.tool,
                capability=call.capability,
                canonical_hash=call.canonical_hash,
                risk=call.risk or "read",
                catalog_version=call.catalog_version,
                decision_id=call.decision_id,
                decision_version=call.decision_version,
                token_present=call.token_present,
                result="dispatched",
                wire={"adapter": "nereidlink", "function": str(refs.get("operation") or refs.get("kind") or "dispatch"), "method": "POST", "rendered_sha256": _hash_payload(refs), "redacted": True},
                timestamp=now,
            )
            for call in updated_calls
        ]
        outbox = [
            _run_event(
                run,
                "run.dispatched",
                now=now,
                extra={
                    "plan_id": plan.plan_id,
                    "result": {"dispatch_status": dispatch_status, "refs": refs},
                },
            )
        ]
        dispatch_refs = [*run.dispatch_refs, refs]
        updated = replace(
            run,
            status="waiting",
            dispatch_refs=dispatch_refs,
            lease_owner=None,
            lease_expires_at=None,
            next_attempt_at=now,
            updated_at=now,
            normalized_input={**run.normalized_input, "plan": plan_payload},
        )
        if dispatch_status.upper() in {"FAILED", "TIMEOUT", "EXPIRED", "NOT_CONNECTED"}:
            detail = f"Link dispatch status {dispatch_status}"
            self._finish_failure(
                updated,
                now,
                error_code="dispatch_failed",
                error_detail=detail,
                result_code="failed",
                steps=updated_steps,
                tool_calls=updated_calls,
                extra_audit=audit_events,
            )
            return
        if dispatch_status.upper() == "SUCCEEDED":
            applied = self._apply_result_payload(
                updated,
                updated_steps,
                updated_calls,
                operation_result or {},
                now,
            )
            final_run, new_steps, new_calls, _result_outbox, processed = applied
            if final_run.status in TERMINAL_RUN_STATUSES:
                final_run = self._with_report(final_run, new_steps, new_calls, now)
                outbox.append(
                    _run_event(
                        final_run,
                        "run.completed"
                        if final_run.status == "completed"
                        else "run.failed",
                        now=now,
                        extra={"result_code": final_run.result_code},
                    )
                )
                audit_events.extend(
                    self._result_audit(final_run, new_steps, new_calls, now)
                )
                self.store.save_run_transition(
                    final_run,
                    new_steps,
                    new_calls,
                    audit_events,
                    outbox,
                    processed_events=processed,
                )
                return
            updated = final_run
            updated_steps, updated_calls = new_steps, new_calls
        self.store.save_run_transition(
            updated, updated_steps, updated_calls, audit_events, outbox
        )

    @staticmethod
    def _reconstruct_plan_payload(
        run: RunRecord, steps: list[StepRecord]
    ) -> dict[str, object]:
        from .plan import PlanStep

        return {
            "plan_id": run.plan_id,
            "schema_version": 2,
            "issued_by": "nereidpilot",
            "sage_evaluation": {
                "decision_id": run.decision_id,
                "version": run.decision_version or 0,
                "result": run.sage_result,
                "trace_ref": run.trace_ref,
            },
            "steps": [
                PlanStep(
                    step_id=step.step_id,
                    tool=step.tool,
                    args=dict(step.args),
                    read_only=step.tool != "invoke_device",
                    confirmation_required=step.tool == "invoke_device",
                ).model_dump(exclude_none=True)
                for step in steps
            ],
            "constraints": {
                "max_steps": 3,
                "deadline": str(
                    run.constraints.get("deadline")
                    or (datetime.now(UTC) + timedelta(hours=1)).isoformat()
                ),
                "local_model_only": True,
            },
        }

    def _poll_waiting(self, run: RunRecord, now: str) -> None:
        steps = self.store.list_run_steps(run.run_id)
        calls = self.store.list_tool_calls(run.run_id)
        processed: list[tuple[str, str]] = []
        outbox: list[OutboxRecord] = []
        fetch_events = getattr(self.link, "fetch_events", None)
        raw_events = fetch_events(run.run_id) if callable(fetch_events) else []
        if not isinstance(raw_events, list):
            raw_events = []
        for raw in raw_events:
            if not isinstance(raw, dict):
                continue
            event_id = str(
                raw.get("event_id")
                or raw.get("id")
                or f"evt-{_hash_payload(raw)[:16]}"
            )
            if self.store.is_event_processed(event_id):
                continue
            if any(existing[0] == event_id for existing in processed):
                continue
            processed.append((event_id, _hash_payload(raw)))
            steps, calls, run, extra_outbox = self._apply_edge_event(
                run, steps, calls, raw, now
            )
            outbox.extend(extra_outbox)
            if run.status in TERMINAL_RUN_STATUSES:
                break
        if (
            run.status not in TERMINAL_RUN_STATUSES
            and steps
            and all(step.status in {"succeeded", "failed", "canceled"} for step in steps)
        ):
            failed = any(step.status == "failed" for step in steps)
            status = "failed" if failed else "completed"
            result_code = "failed" if failed else "succeeded"
            run = replace(
                run,
                status=status,
                result_code=result_code,
                error_code="step_failed" if failed else None,
                error_detail="one or more steps failed" if failed else None,
                completed_at=now,
                updated_at=now,
                lease_owner=None,
                lease_expires_at=None,
                next_attempt_at=None,
            )
        if run.status in TERMINAL_RUN_STATUSES:
            run = self._with_report(run, steps, calls, now)
            outbox.append(
                _run_event(
                    run,
                    "run.completed" if run.status == "completed" else "run.failed",
                    now=now,
                    extra={"result_code": run.result_code},
                )
            )
            audit = self._result_audit(run, steps, calls, now)
            self.store.save_run_transition(
                run, steps, calls, audit, outbox, processed_events=processed
            )
            return
        waiting = replace(
            run,
            status="waiting",
            updated_at=now,
            lease_owner=None,
            lease_expires_at=None,
            next_attempt_at=_next_at(now, self.poll_interval_seconds),
        )
        self.store.save_run_transition(
            waiting, steps, calls, [], outbox, processed_events=processed
        )

    def _apply_edge_event(
        self,
        run: RunRecord,
        steps: list[StepRecord],
        calls: list[ToolCallRecord],
        event: dict[str, object],
        now: str,
    ) -> tuple[list[StepRecord], list[ToolCallRecord], RunRecord, list[OutboxRecord]]:
        event_type = str(event.get("event_type") or event.get("type") or "")
        step_id = str(event.get("step_id") or "")
        result = event.get("result")
        result_map = result if isinstance(result, dict) else {}
        error_raw = event.get("error")
        error_map = error_raw if isinstance(error_raw, dict) else {}
        error_code = str(error_map.get("code") or event.get("error_code") or "") or None
        error_detail = (
            str(error_map.get("message") or event.get("error_detail") or "") or None
        )
        artifact_refs = sanitize_artifact_refs(event.get("artifact_refs"))
        outbox: list[OutboxRecord] = []
        new_steps = list(steps)
        new_calls = list(calls)
        if event_type in {
            "mission.step.succeeded",
            "mission.step.failed",
            "mission.step.skipped",
            "mission.step.started",
            "mission.step.retrying",
        } and step_id:
            status = {
                "mission.step.succeeded": "succeeded",
                "mission.step.failed": "failed",
                "mission.step.skipped": "skipped",
                "mission.step.started": "running",
                "mission.step.retrying": "retrying",
            }[event_type]
            new_steps = [
                replace(
                    step,
                    status=status,
                    result=result_map or step.result,
                    error_code=error_code,
                    error_detail=error_detail,
                    artifact_refs=[*step.artifact_refs, *artifact_refs],
                    updated_at=now,
                    completed_at=now if status in {"succeeded", "failed", "skipped"} else step.completed_at,
                )
                if step.step_id == step_id
                else step
                for step in new_steps
            ]
            new_calls = [
                replace(
                    call,
                    status=status,
                    result=result_map or call.result,
                    error_code=error_code,
                    error_detail=error_detail,
                    artifact_refs=[*call.artifact_refs, *artifact_refs],
                    updated_at=now,
                    completed_at=now if status in {"succeeded", "failed", "skipped"} else call.completed_at,
                )
                if call.step_id == step_id
                else call
                for call in new_calls
            ]
            outbox.append(
                _run_event(
                    run,
                    event_type,
                    now=now,
                    extra={
                        "step_id": step_id,
                        "result": result_map or None,
                        "error": error_map or None,
                        "artifact_refs": artifact_refs,
                    },
                )
            )
        if event_type == "artifact.available":
            target = step_id or (
                new_steps[0].step_id if new_steps else ""
            )
            new_steps = [
                replace(
                    step,
                    artifact_refs=[*step.artifact_refs, *artifact_refs],
                    updated_at=now,
                )
                if step.step_id == target
                else step
                for step in new_steps
            ]
            new_calls = [
                replace(
                    call,
                    artifact_refs=[*call.artifact_refs, *artifact_refs],
                    updated_at=now,
                )
                if call.step_id == target
                else call
                for call in new_calls
            ]
            outbox.append(
                _run_event(run, event_type, now=now, extra={"artifact_refs": artifact_refs})
            )
        if event_type in {
            "mission.completed",
            "agent.completed",
            "run.completed",
        }:
            new_steps = [
                replace(step, status="succeeded", updated_at=now, completed_at=now)
                if step.status not in {"failed", "canceled"}
                else step
                for step in new_steps
            ]
            new_calls = [
                replace(call, status="succeeded", updated_at=now, completed_at=now)
                if call.status not in {"failed", "canceled"}
                else call
                for call in new_calls
            ]
            run = replace(
                run,
                status="completed",
                result_code="succeeded",
                completed_at=now,
                updated_at=now,
            )
        elif event_type in {"mission.failed", "mission.expired", "run.failed"}:
            message = error_detail or f"edge reported {event_type}"
            run = replace(
                run,
                status="failed",
                result_code="failed",
                error_code=error_code or event_type.replace(".", "_"),
                error_detail=message,
                completed_at=now,
                updated_at=now,
            )
        elif event_type == "mission.canceled":
            run = replace(
                run,
                status="canceled",
                result_code="canceled",
                completed_at=now,
                updated_at=now,
            )
        elif event_type == "mission.safety_paused":
            run = replace(
                run,
                result_code="safety_paused",
                updated_at=now,
            )
        return new_steps, new_calls, replace(run, updated_at=now), outbox

    def _apply_result_payload(
        self,
        run: RunRecord,
        steps: list[StepRecord],
        calls: list[ToolCallRecord],
        payload: dict[str, object],
        now: str,
    ) -> tuple[
        RunRecord,
        list[StepRecord],
        list[ToolCallRecord],
        list[OutboxRecord],
        list[tuple[str, str]],
    ]:
        """Apply a synchronous Link delivery result to steps/tool calls."""
        raw_results = payload.get("results") or payload.get("steps")
        results = raw_results if isinstance(raw_results, list) else []
        result_by_step: dict[str, dict[str, object]] = {}
        for item in results:
            if isinstance(item, dict) and item.get("step_id"):
                result_by_step[str(item["step_id"])] = item
        new_steps: list[StepRecord] = []
        new_calls: list[ToolCallRecord] = []
        for step in steps:
            raw = result_by_step.get(step.step_id)
            if raw is None:
                status = "succeeded"
                result = {}
                error_code = None
                error_detail = None
                artifacts: list[dict[str, object]] = []
            else:
                status = str(raw.get("status") or "succeeded")
                raw_result = raw.get("result")
                result = raw_result if isinstance(raw_result, dict) else {}
                error_code = str(raw.get("error_code") or "") or None
                error_detail = str(raw.get("error_detail") or "") or None
                artifacts = sanitize_artifact_refs(raw.get("artifact_refs"))
            new_steps.append(
                replace(
                    step,
                    status=status,
                    result=result,
                    error_code=error_code,
                    error_detail=error_detail,
                    artifact_refs=artifacts or list(step.artifact_refs),
                    updated_at=now,
                    completed_at=now,
                )
            )
        for call in calls:
            raw = result_by_step.get(call.step_id)
            if raw is None:
                status = "succeeded"
                result = {}
                error_code = None
                error_detail = None
                artifacts = []
            else:
                status = str(raw.get("status") or "succeeded")
                raw_result = raw.get("result")
                result = raw_result if isinstance(raw_result, dict) else {}
                error_code = str(raw.get("error_code") or "") or None
                error_detail = str(raw.get("error_detail") or "") or None
                artifacts = sanitize_artifact_refs(raw.get("artifact_refs"))
            new_calls.append(
                replace(
                    call,
                    status=status,
                    result=result,
                    error_code=error_code,
                    error_detail=error_detail,
                    artifact_refs=artifacts or list(call.artifact_refs),
                    updated_at=now,
                    completed_at=now,
                )
            )
        failed = any(step.status == "failed" for step in new_steps)
        status = "failed" if failed else "completed"
        result_code = str(payload.get("result_code") or ("failed" if failed else "succeeded"))
        updated = replace(
            run,
            status=status,
            result_code=result_code,
            error_code="step_failed" if failed else None,
            error_detail="one or more steps failed" if failed else None,
            completed_at=now,
            updated_at=now,
            lease_owner=None,
            lease_expires_at=None,
            next_attempt_at=None,
        )
        processed: list[tuple[str, str]] = [
            (f"delivery-result:{run.run_id}:{run.plan_id}", _hash_payload(payload))
        ]
        return updated, new_steps, new_calls, [], processed

    def _with_report(
        self,
        run: RunRecord,
        steps: list[StepRecord],
        calls: list[ToolCallRecord],
        now: str,
    ) -> RunRecord:
        report = build_run_report(
            run,
            steps,
            calls,
            status=run.status,
            result_code=run.result_code or run.status,
            generated_at=now,
        )
        return replace(run, report=report, updated_at=now)

    def _result_audit(
        self,
        run: RunRecord,
        steps: list[StepRecord],
        calls: list[ToolCallRecord],
        now: str,
    ) -> list[dict[str, object]]:
        audit: list[dict[str, object]] = []
        correlation = run.correlation()
        for step, call in zip(steps, calls, strict=False):
            audit.append(
                build_audit_event(
                    correlation=correlation,
                    tenant_id=run.tenant_id,
                    run_id=run.run_id,
                    plan_id=run.plan_id,
                    step_id=step.step_id,
                    device_id=step.device_id,
                    tool=step.tool,
                    capability=step.capability,
                    canonical_hash=step.canonical_hash,
                    risk=step.risk or "read",
                    catalog_version=call.catalog_version,
                    mission_version=call.mission_version,
                    decision_id=step.decision_id,
                    decision_version=step.decision_version,
                    token_present=call.token_present,
                    grant_id=call.grant_id,
                    result=step.status,
                    error_code=step.error_code,
                    artifact_refs=list(step.artifact_refs),
                    timestamp=now,
                )
            )
        return audit

    def _cancel_transition(
        self,
        run: RunRecord,
        steps: list[StepRecord],
        calls: list[ToolCallRecord],
        now: str,
    ) -> tuple[RunRecord, list[StepRecord], list[ToolCallRecord], list[OutboxRecord]]:
        canceled_steps = [
            replace(
                step,
                status="canceled",
                updated_at=now,
                completed_at=now,
            )
            if step.status not in {"succeeded", "failed", "canceled"}
            else step
            for step in steps
        ]
        canceled_calls = [
            replace(
                call,
                status="canceled",
                updated_at=now,
                completed_at=now,
            )
            if call.status not in {"succeeded", "failed", "canceled"}
            else call
            for call in calls
        ]
        canceled = replace(
            run,
            status="canceled",
            cancel_requested=True,
            result_code="canceled",
            error_code="cancel_requested",
            error_detail="run canceled cooperatively",
            completed_at=now,
            updated_at=now,
            lease_owner=None,
            lease_expires_at=None,
            next_attempt_at=None,
        )
        canceled = self._with_report(canceled, canceled_steps, canceled_calls, now)
        outbox = [
            _run_event(
                canceled,
                "run.canceled",
                now=now,
                extra={"result_code": "canceled"},
            )
        ]
        return canceled, canceled_steps, canceled_calls, outbox

    def _cancel_run(self, run: RunRecord, now: str) -> None:
        steps = self.store.list_run_steps(run.run_id)
        calls = self.store.list_tool_calls(run.run_id)
        canceled, canceled_steps, canceled_calls, outbox = self._cancel_transition(
            run, steps, calls, now
        )
        self.store.save_run_transition(
            canceled,
            canceled_steps,
            canceled_calls,
            self._result_audit(canceled, canceled_steps, canceled_calls, now),
            outbox,
        )

    def _finish_failure(
        self,
        run: RunRecord,
        now: str,
        *,
        error_code: str,
        error_detail: str,
        result_code: str,
        steps: list[StepRecord] | None = None,
        tool_calls: list[ToolCallRecord] | None = None,
        extra_audit: list[dict[str, object]] | None = None,
    ) -> None:
        active_steps = steps if steps is not None else self.store.list_run_steps(run.run_id)
        active_calls = (
            tool_calls
            if tool_calls is not None
            else self.store.list_tool_calls(run.run_id)
        )
        active_steps = [
            replace(
                step,
                status="failed" if step.status not in {"succeeded", "skipped"} else step.status,
                error_code=error_code if step.status != "succeeded" else step.error_code,
                error_detail=error_detail if step.status != "succeeded" else step.error_detail,
                updated_at=now,
                completed_at=now,
            )
            for step in active_steps
        ]
        active_calls = [
            replace(
                call,
                status="failed" if call.status not in {"succeeded", "skipped"} else call.status,
                error_code=error_code if call.status != "succeeded" else call.error_code,
                error_detail=error_detail if call.status != "succeeded" else call.error_detail,
                updated_at=now,
                completed_at=now,
            )
            for call in active_calls
        ]
        failed = replace(
            run,
            status="failed",
            result_code=result_code,
            error_code=error_code,
            error_detail=error_detail,
            completed_at=now,
            updated_at=now,
            lease_owner=None,
            lease_expires_at=None,
            next_attempt_at=None,
        )
        failed = self._with_report(failed, active_steps, active_calls, now)
        outbox = [
            _run_event(
                failed,
                "run.failed",
                now=now,
                extra={
                    "error": {"code": error_code, "message": error_detail},
                    "result_code": result_code,
                },
            )
        ]
        audit = [
            *(extra_audit or []),
            *self._result_audit(failed, active_steps, active_calls, now),
        ]
        self.store.save_run_transition(
            failed, active_steps, active_calls, audit, outbox
        )

    def _retry_or_fail(self, run: RunRecord, now: str, detail: str) -> None:
        steps = self.store.list_run_steps(run.run_id)
        calls = self.store.list_tool_calls(run.run_id)
        if run.attempt_count >= run.max_attempts:
            self._finish_failure(
                run,
                now,
                error_code="worker_error",
                error_detail=detail,
                result_code="failed",
                steps=steps,
                tool_calls=calls,
            )
            return
        delay = min(
            float(2**run.attempt_count), self.max_backoff_seconds
        )
        retrying = replace(
            run,
            status="queued",
            error_code="worker_error",
            error_detail=detail,
            lease_owner=None,
            lease_expires_at=None,
            next_attempt_at=_next_at(now, delay),
            updated_at=now,
        )
        outbox = [
            _run_event(
                retrying,
                "run.retry.scheduled",
                now=now,
                extra={
                    "error": {"code": "worker_error", "message": detail},
                    "next_attempt_at": retrying.next_attempt_at,
                },
            )
        ]
        self.store.save_run_transition(retrying, steps, calls, [], outbox)

    # -- outbox delivery ------------------------------------------------
    def _deliver_outbox_event(self, event: OutboxRecord) -> None:
        payload = event.payload
        application_id = str(payload.get("application_id") or "")
        webhooks = self.store.list_webhooks(application_id) if application_id else []
        if not webhooks:
            return
        body = {
            "event_id": str(payload.get("event_id") or f"evt-{event.id}"),
            "event_type": event.event_type,
            "occurred_at": payload.get("occurred_at") or event.created_at,
            "aggregate_type": event.aggregate_type,
            "aggregate_id": event.aggregate_id,
            "correlation": payload.get("correlation", {}),
            "payload": payload,
        }
        encoded = json.dumps(body, separators=(",", ":"), sort_keys=True)
        for webhook in webhooks:
            if not webhook.active:
                continue
            if webhook.events and event.event_type not in webhook.events:
                continue
            headers = {
                "Content-Type": "application/json",
                "X-Pilot-Event": event.event_type,
                "X-Pilot-Idempotency-Key": event.idempotency_key,
            }
            corr = payload.get("correlation")
            if isinstance(corr, dict) and corr.get("correlation_id"):
                headers["X-Correlation-Id"] = str(corr["correlation_id"])
            if self.webhook_signing_secret:
                digest = hmac.new(
                    self.webhook_signing_secret.encode("utf-8"),
                    encoded.encode("utf-8"),
                    hashlib.sha256,
                ).hexdigest()
                headers["X-Pilot-Signature"] = f"sha256={digest}"
            response = self.webhook_client.post(
                webhook.url, content=encoded, headers=headers
            )
            response.raise_for_status()



def main() -> None:  # pragma: no cover - process entrypoint
    worker = build_worker_from_env()
    worker.run_forever()


if __name__ == "__main__":  # pragma: no cover
    main()
