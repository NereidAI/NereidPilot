# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""FastAPI service: intent -> Plan -> Sage gate -> Link dispatch.

Dispatch policy (double gate, contract §3): only ``allow`` verdicts
are dispatched. ``confirm_required`` and ``deny`` Plans are audited
but never dispatched. ``GET /`` serves the v0.0.1 test UI.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Annotated
from uuid import uuid4

import httpx
import yaml
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel

from .agent_models import (
    TERMINAL_RUN_STATUSES,
    AgentSession,
    OutboxRecord,
    RunCancelRequest,
    RunCreateRequest,
    RunRecord,
    SessionCreateRequest,
    WebhookCreateRequest,
    WebhookRecord,
    new_id,
    now_iso,
)
from .audit import AuditRecord, build_audit_event
from .auth import (
    SESSION_COOKIE,
    Identity,
    jit_user,
    load_config,
    read_session,
    safe_redirect_to,
    sign_session,
    verify_ticket,
)
from .capabilities import canonical_json
from .config import load_predictors
from .dispatch import HttpLinkDispatcher, MockLinkDispatcher
from .fleet import FakeFleetClient, HttpFleetClient
from .grounding import GroundingError, GroundingService, ground_step
from .plan import Plan
from .planner import create_plan
from .predictor import PredictorClient
from .report import report_artifacts
from .sage import FakeSageClient, HttpSageClient
from .store import (
    IdempotencyConflictError,
    MemoryStore,
    PostgresStore,
    Store,
)

app = FastAPI(
    title="NereidPilot",
    version=os.environ.get("PILOT_VERSION", "0.0.0-dev"),
)


def _build_sage_client() -> FakeSageClient | HttpSageClient:
    """HTTP client when SAGE_BASE_URL + SAGE_DECISION_ID are set; fake otherwise."""
    base_url = os.environ.get("SAGE_BASE_URL", "").strip()
    decision_id = os.environ.get("SAGE_DECISION_ID", "").strip()
    if base_url and decision_id:
        return HttpSageClient(base_url, decision_id)
    return FakeSageClient()


def _build_dispatcher() -> MockLinkDispatcher | HttpLinkDispatcher:
    """HTTP client when LINK_BASE_URL + LINK_TENANT are set; mock otherwise."""
    base_url = os.environ.get("LINK_BASE_URL", "").strip()
    tenant = os.environ.get("LINK_TENANT", "").strip()
    if base_url and tenant:
        return HttpLinkDispatcher(
            base_url,
            tenant,
            os.environ.get("LINK_SERVICE_TOKEN", ""),
            client_id=os.environ.get("LINK_CLIENT_ID", ""),
            client_secret=os.environ.get("LINK_CLIENT_SECRET", ""),
        )
    return MockLinkDispatcher()


def _build_fleet_client() -> FakeFleetClient | HttpFleetClient:
    """HTTP Fleet client when FLEET_BASE_URL is set; safe fake otherwise."""
    base_url = os.environ.get("FLEET_BASE_URL", "").strip()
    if base_url:
        return HttpFleetClient(
            base_url,
            os.environ.get(
                "FLEET_TENANT_ID",
                os.environ.get("LINK_TENANT", "default"),
            ),
            os.environ.get("FLEET_SERVICE_TOKEN", ""),
        )
    return FakeFleetClient()


sage_client = _build_sage_client()
dispatcher = _build_dispatcher()
fleet_client = _build_fleet_client()
sso = load_config()
SESSION_SECRET = os.environ.get("PILOT_SESSION_SECRET", "dev-only-change-me")


def current_identity(request: Request) -> Identity:
    """Resolve the session identity; 401 when SSO mode requires one."""
    if sso.mode == "local":
        # Break-glass local administrator (same account as the suite).
        return Identity(
            sub="admin",
            email="admin@nereidai.local",
            name="Admin",
            preferred_username="admin",
            roles=["admin"],
        )
    identity = read_session(SESSION_SECRET, request.cookies.get(SESSION_COOKIE))
    if identity is None:
        raise HTTPException(status_code=401, detail="unauthenticated")
    return identity


def _build_store() -> Store:
    """PostgreSQL when DATABASE_URL is set; memory otherwise (tests/dev)."""
    url = os.environ.get("DATABASE_URL")
    return PostgresStore(url) if url else MemoryStore()


store: Store = _build_store()

_CORRELATION_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _resolve_correlation_id(request: Request, explicit: str | None = None) -> str:
    """Honor a valid inbound correlation header/body, else generate one."""
    candidate = request.headers.get("X-Correlation-Id", "").strip()
    if not candidate and explicit:
        candidate = explicit.strip()
    if candidate and _CORRELATION_RE.match(candidate):
        return candidate
    return str(uuid4())


def _canonical_hash(payload: object) -> str:
    import hashlib

    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _run_event_payload(
    run: RunRecord,
    event_type: str,
    *,
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    event_id = new_id("evt")
    timestamp = now_iso()
    payload: dict[str, object] = {
        "event_version": "nereid.event/v1",
        "event_id": event_id,
        "event_type": event_type,
        "occurred_at": timestamp,
        "source": {"product": "nereidpilot", "device_id": "", "edge_id": ""},
        "tenant_id": run.tenant_id,
        "application_id": run.application_id,
        "correlation": run.correlation(),
        "result": None,
        "error": None,
        "artifact_refs": [],
    }
    if extra:
        payload.update(extra)
    return payload


class IntentRequest(BaseModel):
    """Inbound intent from a business application."""

    intent: str
    confirmation_token: str | None = None


class PlanResponse(BaseModel):
    """Plan plus its Sage verdict and dispatch outcome."""

    plan: Plan
    dispatched: bool
    dispatch_status: str | None = None


def _first_device_id(plan: Plan) -> str | None:
    """Extract the first device_id mentioned in step args, if any."""
    for step in plan.steps:
        if "device_id" in step.args:
            return str(step.args["device_id"])
    return None


_STARTED_AT = time.time()


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe (legacy alias of /healthz)."""
    return {"status": "ok"}


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness probe: process is up (no store check)."""
    return {"status": "ok"}


@app.get("/ping")
def ping() -> PlainTextResponse:
    """Trivial liveness ping."""
    return PlainTextResponse("pong")


@app.get("/readyz")
def readyz() -> dict[str, str]:
    """Readiness probe: store reachable (plans/audit aggregates)."""
    try:
        store.dashboard_stats()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="not_ready") from exc
    return {"status": "ready"}


@app.get("/metrics")
def metrics() -> PlainTextResponse:
    """Prometheus text metrics derived from stored Plans/audit."""
    try:
        stats = store.dashboard_stats()
    except Exception:  # noqa: BLE001 - scrape fails closed on store error
        return PlainTextResponse("nereidpilot_scrape_error 1\n", status_code=503)
    raw_verdicts = stats.get("verdicts", {})
    verdicts: dict[str, int] = raw_verdicts if isinstance(raw_verdicts, dict) else {}
    lines = [
        "# HELP nereidpilot_uptime_seconds Process uptime in seconds.",
        "# TYPE nereidpilot_uptime_seconds gauge",
        f"nereidpilot_uptime_seconds {time.time() - _STARTED_AT:.0f}",
        "# HELP nereidpilot_plans_total Total plans stored.",
        "# TYPE nereidpilot_plans_total counter",
        f"nereidpilot_plans_total {stats.get('total_plans', 0)}",
        "# HELP nereidpilot_plans_dispatched_total Plans dispatched (Sage allow only).",
        "# TYPE nereidpilot_plans_dispatched_total counter",
        f"nereidpilot_plans_dispatched_total {stats.get('dispatched', 0)}",
        "# HELP nereidpilot_audit_records_total Audit records stored.",
        "# TYPE nereidpilot_audit_records_total counter",
        f"nereidpilot_audit_records_total {stats.get('audit_records', 0)}",
        "# HELP nereidpilot_plans_by_sage_result Plans by Sage verdict.",
        "# TYPE nereidpilot_plans_by_sage_result counter",
    ]
    for result in sorted(verdicts):
        lines.append(f'nereidpilot_plans_by_sage_result{{result="{result}"}} {verdicts[result]}')
    return PlainTextResponse("\n".join(lines) + "\n")


@app.get("/openapi.yaml", include_in_schema=False)
def openapi_yaml() -> PlainTextResponse:
    """OpenAPI definition as YAML (Swagger UI / codegen companion)."""
    body = yaml.safe_dump(app.openapi(), sort_keys=False)
    return PlainTextResponse(body, media_type="text/yaml; charset=utf-8")


@app.get("/auth/login")
def login() -> RedirectResponse:
    """Send the browser to NS; ``to`` is the validated return path."""
    if sso.mode == "local" or not sso.ns_base_url:
        return RedirectResponse("/", status_code=302)
    return RedirectResponse(
        f"{sso.ns_base_url}/auth/enter/{sso.client_id}?to=%2F",
        status_code=302,
    )


@app.get("/auth/ns-callback")
def ns_callback(request: Request) -> RedirectResponse:
    """Public callback: verify the NS ticket, mint a local session."""
    ticket = request.query_params.get("ticket", "")
    if not ticket:
        raise HTTPException(status_code=400, detail="missing ticket")
    try:
        identity = verify_ticket(sso, ticket)
    except httpx.HTTPError:
        # Burned/expired tickets bounce back to the NS entry, never a trace.
        return RedirectResponse(f"{sso.ns_base_url}/auth/enter/{sso.client_id}", status_code=302)
    jit_user(store, identity)
    response = RedirectResponse(safe_redirect_to(request.query_params.get("to")), status_code=302)
    response.set_cookie(
        SESSION_COOKIE,
        sign_session(SESSION_SECRET, identity),
        httponly=True,
        samesite="lax",
        path="/",
    )
    return response


@app.get("/auth/me")
def auth_me(identity: Annotated[Identity, Depends(current_identity)]) -> dict[str, object]:
    """Return the current session identity (401 when unauthenticated)."""
    return {
        "sub": identity.sub,
        "email": identity.email,
        "name": identity.name,
        "preferred_username": identity.preferred_username,
        "roles": identity.roles,
        "mode": sso.mode,
    }


@app.get("/auth/logout")
def logout() -> RedirectResponse:
    """Clear the local session, then hand logout to NS."""
    response = RedirectResponse(f"{sso.ns_base_url}/auth/logout", status_code=302)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.post("/plans", response_model=PlanResponse)
def create_plan_endpoint(
    payload: IntentRequest,
    request: Request,
    response: Response,
    identity: Annotated[Identity, Depends(current_identity)],
) -> PlanResponse:
    """Create a Plan, evaluate it with Sage, dispatch only if allowed."""
    correlation_id = _resolve_correlation_id(request)
    response.headers["X-Correlation-Id"] = correlation_id
    predictors = load_predictors()
    if not predictors:
        # Fall back to the predictor saved in Settings (per user).
        stored = store.get_settings(identity.sub).get("predictor")
        if isinstance(stored, dict) and stored.get("base_url"):
            from .config import Predictor

            predictors = [
                Predictor(
                    predictor_id="settings",
                    base_url=str(stored["base_url"]),
                    model=str(stored["model"]),
                    api_key=str(stored.get("api_key", "")),
                    timeout_seconds=float(stored.get("timeout_seconds", 30.0)),
                    max_steps=int(stored.get("max_steps", 3)),
                )
            ]
    predictor_client = PredictorClient(predictors[0]) if predictors else None
    discovery = GroundingService(fleet=fleet_client, link=dispatcher).discover()
    plan = create_plan(
        payload.intent,
        sage_client,
        predictors,
        predictor_client,
        confirmation_token=payload.confirmation_token,
        discovery=discovery,
    )
    evaluation = plan.sage_evaluation
    result = evaluation["result"]
    dispatched = False
    dispatch_status: str | None = None
    legacy_wrapper_used = False
    if result == "allow":
        gateway = os.environ.get("LINK_GATEWAY_ID", "").strip()
        if gateway:
            # Whole-gateway operation invoke: Link requires a human
            # operator principal; a machine service token is rejected.
            # This legacy /plans path keeps the documented {"plan": ...}
            # compatibility wrapper and records legacy_plan_wrapper.
            legacy_wrapper_used = True
            invoked = dispatcher.invoke_operation(
                gateway,
                "agent.plan",
                {"plan": plan.model_dump(exclude_none=True)},
                auth_token=os.environ.get("LINK_OPERATOR_TOKEN", ""),
            )
            dispatch_status = invoked.status
        else:
            outcome = dispatcher.dispatch(plan)
            dispatch_status = outcome.status
        dispatched = True
    store.save_plan(plan, payload.intent, dispatched)
    store.save_audit(
        AuditRecord(
            plan_id=plan.plan_id,
            decision_id=str(evaluation["decision_id"]),
            decision_version=int(str(evaluation["version"])),
            device_id=_first_device_id(plan),
            confirmation_token_present=bool(payload.confirmation_token),
            result="dispatched" if dispatched else f"held:{result}",
        )
    )
    correlation = {
        "plan_id": plan.plan_id,
        "correlation_id": correlation_id,
    }
    plan_catalog_version = (
        f"{plan.capability_catalog}@{plan.catalog_version}"
        if plan.capability_catalog and plan.catalog_version
        else ""
    )
    plan_risk = "write" if any(not step.read_only for step in plan.steps) else "read"
    audit_result = (
        "dispatched"
        if dispatched
        else ("planned" if result == "allow" else f"held:{result}")
    )
    store.save_audit_event(
        build_audit_event(
            correlation=correlation,
            tenant_id="default",
            plan_id=plan.plan_id,
            tool="plan",
            capability="",
            risk=plan_risk,
            catalog_version=plan_catalog_version,
            decision_id=str(evaluation["decision_id"]),
            decision_version=int(str(evaluation["version"])),
            token_present=bool(payload.confirmation_token),
            result=audit_result,
        )
    )
    for plan_step in plan.steps:
        try:
            grounded = ground_step(plan_step, discovery)
        except GroundingError:
            continue
        store.save_audit_event(
            build_audit_event(
                correlation=correlation,
                tenant_id="default",
                plan_id=plan.plan_id,
                step_id=plan_step.step_id,
                device_id=grounded.device_id,
                tool=plan_step.tool,
                capability=grounded.capability,
                canonical_hash=grounded.canonical_hash,
                risk=grounded.risk or "read",
                catalog_version=grounded.catalog_version,
                decision_id=str(evaluation["decision_id"]),
                decision_version=int(str(evaluation["version"])),
                token_present=bool(payload.confirmation_token),
                result=audit_result,
            )
        )
    if legacy_wrapper_used:
        store.save_audit_event(
            build_audit_event(
                correlation=correlation,
                tenant_id="default",
                plan_id=plan.plan_id,
                device_id=_first_device_id(plan) or "",
                tool="agent.plan",
                capability="",
                risk=plan_risk,
                catalog_version=plan_catalog_version,
                decision_id=str(evaluation["decision_id"]),
                decision_version=int(str(evaluation["version"])),
                token_present=bool(payload.confirmation_token),
                result="legacy_plan_wrapper",
            )
        )
    return PlanResponse(plan=plan, dispatched=dispatched, dispatch_status=dispatch_status)


@app.get("/settings")
def get_settings(identity: Annotated[Identity, Depends(current_identity)]) -> dict[str, object]:
    """Return the caller's persisted settings."""
    return store.get_settings(identity.sub)


@app.put("/settings")
def put_settings(
    settings: dict[str, object], identity: Annotated[Identity, Depends(current_identity)]
) -> dict[str, object]:
    """Persist the caller's settings (language, UI preferences)."""
    store.save_settings(identity.sub, settings)
    return store.get_settings(identity.sub)


class ProfileUpdate(BaseModel):
    """Editable profile fields; email and roles stay server-owned."""

    name: str | None = None
    preferred_username: str | None = None


@app.patch("/profile")
def patch_profile(
    update: ProfileUpdate, identity: Annotated[Identity, Depends(current_identity)]
) -> dict[str, object]:
    """Edit local user name/username, persisted in PostgreSQL."""
    store.update_profile(identity.sub, update.name, update.preferred_username)
    return {"sub": identity.sub, "name": update.name, "preferred_username": update.preferred_username}


class PredictorTestRequest(BaseModel):
    """Connection test for one OpenAI-compatible predictor entry."""

    base_url: str
    model: str
    protocol: str = "openai"
    api_key: str | None = None
    timeout_seconds: float = 30.0


@app.post("/predictors/test")
def test_predictor(
    request: PredictorTestRequest,
    identity: Annotated[Identity, Depends(current_identity)],
) -> dict[str, object]:
    """Test a predictor endpoint (auth + chat ping) without persisting it."""
    if request.protocol != "openai":
        raise HTTPException(status_code=400, detail=f"unsupported protocol: {request.protocol}")
    from .config import Predictor

    predictor = Predictor(
        predictor_id="test",
        base_url=request.base_url,
        model=request.model,
        protocol=request.protocol,
        timeout_seconds=request.timeout_seconds,
        api_key=request.api_key or "",
    )
    return PredictorClient(predictor).test_connection()


@app.get("/plans/{plan_id}")
def get_plan(plan_id: str, identity: Annotated[Identity, Depends(current_identity)]) -> dict[str, object]:
    """Return the stored Plan detail plus its audit record, by plan_id."""
    stored = store.get_plan(plan_id)
    if stored is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="plan not found")
    audit = next(
        (r for r in store.list_audit() if r.plan_id == plan_id),
        None,
    )
    return {
        **stored,
        "audit": (
            {
                "plan_id": audit.plan_id,
                "decision_id": audit.decision_id,
                "decision_version": audit.decision_version,
                "device_id": audit.device_id,
                "confirmation_token_present": audit.confirmation_token_present,
                "result": audit.result,
                "timestamp": audit.timestamp,
            }
            if audit
            else None
        ),
    }


@app.get("/dashboard")
def dashboard(identity: Annotated[Identity, Depends(current_identity)]) -> dict[str, object]:
    """Aggregate counts for the dashboard overview."""
    return store.dashboard_stats()


@app.get("/audit")
def list_audit(identity: Annotated[Identity, Depends(current_identity)]) -> list[dict[str, object]]:
    """Return audit records, newest first, keyed by plan_id."""
    return [
        {
            "plan_id": record.plan_id,
            "decision_id": record.decision_id,
            "decision_version": record.decision_version,
            "device_id": record.device_id,
            "confirmation_token_present": record.confirmation_token_present,
            "result": record.result,
            "timestamp": record.timestamp,
        }
        for record in store.list_audit()
    ]


def _run_response(run: RunRecord) -> dict[str, object]:
    """Serialize one run with generic step/tool-call/artifact collections."""
    body = run.to_dict()
    body["steps"] = [step.to_dict() for step in store.list_run_steps(run.run_id)]
    body["tool_calls"] = [
        call.to_dict() for call in store.list_tool_calls(run.run_id)
    ]
    body["artifacts"] = report_artifacts(run.report)
    return body


@app.post("/api/v1/agent/sessions", status_code=status.HTTP_201_CREATED)
def create_agent_session(
    payload: SessionCreateRequest,
    request: Request,
    response: Response,
    identity: Annotated[Identity, Depends(current_identity)],
) -> dict[str, object]:
    """Create a durable application session with a stable correlation id."""
    correlation_id = _resolve_correlation_id(request, payload.correlation_id)
    timestamp = now_iso()
    session = AgentSession(
        session_id=new_id("sess"),
        application_id=payload.application_id,
        tenant_id=payload.tenant_id,
        correlation_id=correlation_id,
        metadata=dict(payload.metadata),
        created_by=identity.sub,
        created_at=timestamp,
        updated_at=timestamp,
    )
    store.create_session(session)
    response.headers["X-Correlation-Id"] = correlation_id
    body = session.to_dict()
    body["correlation_id"] = correlation_id
    return body


@app.post("/api/v1/agent/sessions/{session_id}/runs")
def create_agent_run(
    session_id: str,
    payload: RunCreateRequest,
    request: Request,
    response: Response,
    identity: Annotated[Identity, Depends(current_identity)],
) -> dict[str, object]:
    """Accept natural-language input or a structured work request idempotently."""
    del identity
    session = store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    application_id = payload.application_id or session.application_id
    if application_id != session.application_id:
        raise HTTPException(
            status_code=400,
            detail="application_id does not match session application_id",
        )
    input_text = (payload.input or "").strip()
    if not input_text and not payload.work_request:
        raise HTTPException(
            status_code=400, detail="input or work_request is required"
        )
    correlation_id = _resolve_correlation_id(request, payload.correlation_id)
    work_request = dict(payload.work_request or {})
    constraints = dict(payload.constraints)
    existing_constraints = work_request.get("constraints")
    if isinstance(existing_constraints, dict):
        constraints = {**existing_constraints, **constraints}
    raw_token = constraints.pop("confirmation_token", None)
    if not raw_token:
        raw_token = work_request.pop("confirmation_token", None)
    else:
        work_request.pop("confirmation_token", None)
    token_present = bool(raw_token or constraints.get("confirmation_token_present"))
    constraints.pop("confirmation_token", None)
    if token_present:
        constraints["confirmation_token_present"] = True
    if constraints:
        work_request["constraints"] = constraints
    # Sanitized fingerprint/hash: raw secrets are never persisted or echoed.
    fingerprint = {
        "session_id": session.session_id,
        "application_id": application_id,
        "input": input_text,
        "work_request": work_request,
        "constraints": constraints,
    }
    request_hash = _canonical_hash(fingerprint)
    run_id = new_id("run")
    correlation_map = {
        "session_id": session.session_id,
        "run_id": run_id,
        "work_request_id": str(work_request.get("work_request_id") or ""),
        "work_set_id": str(work_request.get("work_set_id") or ""),
        "job_id": str(work_request.get("job_id") or ""),
        "mission_id": str(work_request.get("mission_id") or ""),
        "plan_id": "",
        "correlation_id": correlation_id,
    }
    work_request["correlation"] = correlation_map
    timestamp = now_iso()
    run = RunRecord(
        run_id=run_id,
        session_id=session.session_id,
        application_id=application_id,
        tenant_id=session.tenant_id,
        idempotency_key=payload.idempotency_key or "",
        request_hash=request_hash,
        correlation_id=correlation_id,
        trigger_kind="api",
        status="queued",
        input_text=input_text,
        work_request=work_request,
        constraints=constraints,
        normalized_input={
            "input": input_text,
            "work_request": work_request,
            "constraints": constraints,
            "correlation": correlation_map,
        },
        created_at=timestamp,
        updated_at=timestamp,
    )
    event_id = new_id("evt")
    outbox = OutboxRecord(
        aggregate_type="run",
        aggregate_id=run_id,
        event_type="run.queued",
        payload={
            "event_version": "nereid.event/v1",
            "event_id": event_id,
            "event_type": "run.queued",
            "occurred_at": timestamp,
            "source": {"product": "nereidpilot", "device_id": "", "edge_id": ""},
            "tenant_id": run.tenant_id,
            "application_id": run.application_id,
            "correlation": run.correlation(),
            "result": None,
            "error": None,
            "artifact_refs": [],
        },
        idempotency_key=f"event:{run_id}:run.queued:{event_id}",
        created_at=timestamp,
        next_attempt_at=timestamp,
    )
    audit = build_audit_event(
        correlation=run.correlation(),
        tenant_id=run.tenant_id,
        run_id=run_id,
        risk="read",
        result="run.queued",
        timestamp=timestamp,
    )
    try:
        stored, created = store.create_run_idempotent(run, [outbox], [audit])
    except IdempotencyConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    response.headers["X-Correlation-Id"] = stored.correlation_id or correlation_id
    response.status_code = (
        status.HTTP_201_CREATED if created else status.HTTP_200_OK
    )
    return _run_response(stored)


@app.get("/api/v1/agent/runs/{run_id}")
def get_agent_run(
    run_id: str,
    response: Response,
    identity: Annotated[Identity, Depends(current_identity)],
) -> dict[str, object]:
    """Return durable run status, steps, tool calls, report and artifacts."""
    del identity
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    store.save_audit_event(
        build_audit_event(
            correlation=run.correlation(),
            tenant_id=run.tenant_id,
            run_id=run.run_id,
            plan_id=run.plan_id,
            risk="read",
            result="run.read",
        )
    )
    response.headers["X-Correlation-Id"] = run.correlation_id
    return _run_response(run)


@app.get("/api/v1/agent/runs/{run_id}/events")
def get_agent_run_events(
    run_id: str,
    response: Response,
    identity: Annotated[Identity, Depends(current_identity)],
) -> dict[str, object]:
    """Return ordered run outbox events (always an array, never null)."""
    del identity
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    store.save_audit_event(
        build_audit_event(
            correlation=run.correlation(),
            tenant_id=run.tenant_id,
            run_id=run.run_id,
            plan_id=run.plan_id,
            risk="read",
            result="events.read",
        )
    )
    events = [event.to_dict() for event in store.list_run_events(run_id)]
    response.headers["X-Correlation-Id"] = run.correlation_id
    return {"run_id": run_id, "events": events}


@app.post("/api/v1/agent/runs/{run_id}/cancel")
def cancel_agent_run(
    run_id: str,
    response: Response,
    identity: Annotated[Identity, Depends(current_identity)],
    payload: RunCancelRequest | None = None,
) -> dict[str, object]:
    """Request cooperative cancellation; the worker records the transition."""
    del identity
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    response.headers["X-Correlation-Id"] = run.correlation_id
    if run.status in TERMINAL_RUN_STATUSES and not run.cancel_requested:
        return _run_response(run)
    reason = payload.reason if payload is not None else ""
    timestamp = now_iso()
    event = OutboxRecord(
        aggregate_type="run",
        aggregate_id=run_id,
        event_type="run.cancel.requested",
        payload=_run_event_payload(
            run, "run.cancel.requested", extra={"reason": reason}
        ),
        idempotency_key=f"cancel:{run_id}:{uuid4().hex}",
        created_at=timestamp,
        next_attempt_at=timestamp,
    )
    audit = build_audit_event(
        correlation=run.correlation(),
        tenant_id=run.tenant_id,
        run_id=run_id,
        plan_id=run.plan_id,
        risk="write",
        result="cancel_requested",
        timestamp=timestamp,
    )
    updated = store.request_run_cancel(run_id, event, audit)
    if updated is None:
        raise HTTPException(status_code=404, detail="run not found")
    return _run_response(updated)


@app.post(
    "/api/v1/agent/applications/{app_id}/webhooks",
    status_code=status.HTTP_201_CREATED,
)
def register_application_webhook(
    app_id: str,
    payload: WebhookCreateRequest,
    request: Request,
    response: Response,
    identity: Annotated[Identity, Depends(current_identity)],
) -> dict[str, object]:
    """Register an application webhook URL and event filter (no secrets)."""
    del identity
    from urllib.parse import urlsplit

    parsed = urlsplit(payload.url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(status_code=400, detail="webhook url must be http(s)")
    timestamp = now_iso()
    webhook = WebhookRecord(
        webhook_id=new_id("wh"),
        application_id=app_id,
        url=payload.url,
        events=list(payload.events),
        description=payload.description,
        active=True,
        created_at=timestamp,
        updated_at=timestamp,
    )
    stored = store.save_webhook(webhook)
    response.headers["X-Correlation-Id"] = _resolve_correlation_id(request)
    return stored.to_dict()


@app.get("/")
def ui() -> FileResponse:
    """Serve the v0.0.1 test UI (single static page, no build step)."""
    return FileResponse(Path(__file__).resolve().parent / "static" / "index.html")
