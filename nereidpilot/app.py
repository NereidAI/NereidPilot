# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""FastAPI service: intent -> Plan -> Sage gate -> Link dispatch.

Dispatch policy (double gate, contract §3): only ``allow`` verdicts
are dispatched. ``confirm_required`` and ``deny`` Plans are audited
but never dispatched. ``GET /`` serves the v0.0.1 test UI.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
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
from .dispatch import MockLinkDispatcher
from .plan import Plan
from .planner import create_plan
from .sage import FakeSageClient
from .store import MemoryStore, PlanStore, PostgresStore

app = FastAPI(title="NereidPilot")
sage_client = FakeSageClient()
dispatcher = MockLinkDispatcher()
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


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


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
    plan = create_plan(request.intent, sage_client, load_predictors())
    evaluation = plan.sage_evaluation
    result = evaluation["result"]
    dispatched = False
    dispatch_status: str | None = None
    if result == "allow":
        outcome = dispatcher.dispatch(plan)
        dispatched = True
        dispatch_status = outcome.status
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
