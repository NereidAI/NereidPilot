# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""FastAPI service: intent -> Plan -> Sage gate -> Link dispatch.

Dispatch policy (double gate, contract §3): only ``allow`` verdicts
are dispatched. ``confirm_required`` and ``deny`` Plans are audited
but never dispatched. ``GET /`` serves the v0.0.1 test UI.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Annotated

import httpx
import yaml
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel

from .audit import AuditRecord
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
from .config import load_predictors
from .dispatch import HttpLinkDispatcher, MockLinkDispatcher
from .plan import Plan
from .planner import create_plan
from .predictor import PredictorClient
from .sage import FakeSageClient, HttpSageClient
from .store import MemoryStore, PlanStore, PostgresStore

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


sage_client = _build_sage_client()
dispatcher = _build_dispatcher()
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


def _build_store() -> PlanStore:
    """PostgreSQL when DATABASE_URL is set; memory otherwise (tests/dev)."""
    url = os.environ.get("DATABASE_URL")
    return PostgresStore(url) if url else MemoryStore()


store: PlanStore = _build_store()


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
    request: IntentRequest, identity: Annotated[Identity, Depends(current_identity)]
) -> PlanResponse:
    """Create a Plan, evaluate it with Sage, dispatch only if allowed."""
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
    devices: list[dict[str, str]] | None = None
    if os.environ.get("LINK_BASE_URL") and os.environ.get("LINK_TENANT"):
        devices = dispatcher.fetch_device_ids()
    plan = create_plan(
        request.intent,
        sage_client,
        predictors,
        predictor_client,
        confirmation_token=request.confirmation_token,
        devices=devices,
    )
    evaluation = plan.sage_evaluation
    result = evaluation["result"]
    dispatched = False
    dispatch_status: str | None = None
    if result == "allow":
        gateway = os.environ.get("LINK_GATEWAY_ID", "").strip()
        if gateway:
            # Whole-gateway operation invoke: Link requires a human
            # operator principal; a machine service token is rejected.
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
    store.save_plan(plan, request.intent, dispatched)
    store.save_audit(
        AuditRecord(
            plan_id=plan.plan_id,
            decision_id=str(evaluation["decision_id"]),
            decision_version=int(str(evaluation["version"])),
            device_id=_first_device_id(plan),
            confirmation_token_present=bool(request.confirmation_token),
            result="dispatched" if dispatched else f"held:{result}",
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


@app.get("/")
def ui() -> FileResponse:
    """Serve the v0.0.1 test UI (single static page, no build step)."""
    return FileResponse(Path(__file__).resolve().parent / "static" / "index.html")
