# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Dispatch through NereidLink northbound APIs.

Pilot never calls a device directly. ``MockLinkDispatcher`` stands in for
the Link northbound API in tests/local runs; ``HttpLinkDispatcher`` is a
thin HTTP client over the same interface. New deliveries use the versioned
``nereid.delivery/v1`` envelope passed as operation ``params`` with no
nested ``plan`` wrapper. The legacy ``{"plan": ...}`` body remains only
for the existing synchronous ``/plans`` compatibility call and emits an
audit marker on the caller side.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol, cast
from uuid import uuid4

import httpx

from .plan import Plan

Lifecycle = Literal[
    "QUEUED",
    "DELIVERED",
    "SUCCEEDED",
    "FAILED",
    "TIMEOUT",
    "NOT_CONNECTED",
    "EXPIRED",
]

_VALID_LIFECYCLES: frozenset[str] = frozenset(
    {"QUEUED", "DELIVERED", "SUCCEEDED", "FAILED", "TIMEOUT", "NOT_CONNECTED", "EXPIRED"}
)

OPERATION_SCOPES: dict[str, str] = {
    "agent.plan": "agent.plan.invoke",
    "agent.mission": "agent.mission.invoke",
    "agent.event": "agent.event.write",
    "artifact.upload": "artifact.write",
}

_PAYLOAD_TYPES: dict[str, str] = {
    "agent.plan": "agent.plan/v1",
    "agent.mission": "agent.mission/v1",
    "agent.event": "agent.event/v1",
    "artifact.upload": "artifact/v1",
}


def build_delivery_envelope(
    *,
    operation: str,
    payload: dict[str, Any],
    tenant_id: str,
    gateway_id: str,
    device_id: str,
    correlation: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    message_id: str | None = None,
    payload_type: str | None = None,
    payload_version: str = "1.0.0",
    cloud_decision_ref: str = "",
    issued_at: str | None = None,
    expires_at: str | None = None,
) -> dict[str, object]:
    """Build a schema-shaped ``nereid.delivery/v1`` operation envelope.

    New ``agent.mission`` payloads must be the direct Mission object; the
    legacy ``{"plan": ...}`` wrapper is never added here.
    """
    if operation not in OPERATION_SCOPES:
        raise ValueError(f"unsupported delivery operation: {operation!r}")
    if not tenant_id or not gateway_id or not device_id:
        raise ValueError("tenant_id, gateway_id and device_id are required")
    issued = issued_at or datetime.now(UTC).isoformat()
    expires = expires_at or (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    correlation_source = correlation if isinstance(correlation, dict) else {}
    corr_keys = (
        "session_id",
        "run_id",
        "work_request_id",
        "work_set_id",
        "job_id",
        "mission_id",
        "plan_id",
    )
    normalized_corr = {
        key: str(correlation_source.get(key, "") or "") for key in corr_keys
    }
    stable_idempotency = idempotency_key or f"delivery-{uuid4().hex}"
    return {
        "delivery_version": "nereid.delivery/v1",
        "message_id": message_id or f"msg-{uuid4().hex}",
        "idempotency_key": stable_idempotency,
        "issued_at": issued,
        "expires_at": expires,
        "tenant_id": tenant_id,
        "gateway_id": gateway_id,
        "device_id": device_id,
        "operation": operation,
        "correlation": normalized_corr,
        "payload_type": payload_type or _PAYLOAD_TYPES[operation],
        "payload_version": payload_version,
        "payload": payload,
        "auth": {
            "mode": "link_machine_bearer",
            "scope": OPERATION_SCOPES[operation],
            "cloud_decision_ref": cloud_decision_ref,
        },
    }


def legacy_plan_wrapper(plan: Plan) -> dict[str, object]:
    """Legacy ``agent.plan`` wrapper retained only for compatibility."""
    return {"plan": plan.model_dump(exclude_none=True)}


@dataclass(frozen=True)
class DispatchResult:
    """Delivery truth for a Plan, from the Link command lifecycle."""

    command_id: str
    status: Lifecycle


@dataclass(frozen=True)
class OperationInvokeResult:
    """Result of a whole-gateway operation invoke on Link."""

    task_id: str
    status: str
    operation: str
    result: dict[str, object] | None = None


class LinkDispatcher(Protocol):
    """Sends Plans/Missions through Link northbound APIs."""

    def dispatch(
        self,
        plan: Plan,
        *,
        idempotency_key: str = "",
        correlation: dict[str, str] | None = None,
        timeout_ms: int = 60_000,
    ) -> DispatchResult: ...

    def invoke_operation(
        self,
        gateway: str,
        operation: str,
        params: dict[str, object],
        *,
        auth_token: str = "",
        step_up_id: str = "",
    ) -> OperationInvokeResult: ...

    def invoke_delivery(
        self,
        gateway: str,
        envelope: dict[str, object],
        *,
        auth_token: str = "",
        step_up_id: str = "",
    ) -> OperationInvokeResult: ...

    def fetch_device_ids(self) -> list[dict[str, str]]: ...

    def fetch_devices(self) -> list[dict[str, object]]: ...

    def fetch_events(
        self, run_id: str, *, limit: int = 100
    ) -> list[dict[str, object]]: ...

    def sign_blob(self, key: str) -> dict[str, object]: ...


class HttpLinkDispatcher:
    """HTTP Link client with injectable ``httpx.Client`` for tests.

    Auth is OAuth2 ``client_credentials`` against ``/v1/auth/token``
    (cached, refreshed lazily); a static ``service_token`` is kept only as
    a dev fallback. Gateway operation invoke uses human operator tokens
    where Link requires ``OPERATION_HUMAN_ONLY``; no token is hard-coded.
    """

    def __init__(
        self,
        base_url: str,
        tenant: str,
        service_token: str = "",
        client: httpx.Client | None = None,
        client_id: str = "",
        client_secret: str = "",
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._tenant = tenant
        self._service_token = service_token
        self._client_id = client_id
        self._client_secret = client_secret
        self._cached_token: tuple[str, float] | None = None
        self._client = client or httpx.Client(timeout=30.0)

    def _auth_headers(self) -> dict[str, str]:
        """Machine auth: cached OAuth2 token, else static fallback."""
        if self._client_id and self._client_secret:
            token = self._machine_token()
            if token:
                return {"Authorization": f"Bearer {token}"}
        if self._service_token:
            return {"Authorization": f"Bearer {self._service_token}"}
        return {}

    def _machine_token(self) -> str:
        """Exchange client credentials for a cached access token."""
        import time

        if self._cached_token and self._cached_token[1] > time.monotonic():
            return self._cached_token[0]
        response = self._client.post(
            f"{self._base_url}/v1/auth/token",
            json={
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            },
        )
        response.raise_for_status()
        data = response.json()
        token = str(data.get("access_token", ""))
        expires_in = float(data.get("expires_in", 0))
        if not token or expires_in <= 0:
            return ""
        self._cached_token = (token, time.monotonic() + max(expires_in - 30.0, 0.0))
        return token

    def dispatch(
        self,
        plan: Plan,
        *,
        idempotency_key: str = "",
        correlation: dict[str, str] | None = None,
        timeout_ms: int = 60_000,
    ) -> DispatchResult:
        device_ids = sorted(
            {
                str(step.args["device_id"])
                for step in plan.steps
                if step.args.get("device_id") not in (None, "")
            }
        )
        headers = self._auth_headers()
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        corr_id = ""
        if isinstance(correlation, dict):
            corr_id = str(correlation.get("correlation_id") or correlation.get("run_id") or "")
        if corr_id:
            headers["X-Correlation-Id"] = corr_id
        response = self._client.post(
            f"{self._base_url}/v1/tenants/{self._tenant}/command-tasks",
            json={
                "name": plan.plan_id,
                "params": plan.model_dump(exclude_none=True),
                "timeout_ms": timeout_ms,
                "device_ids": device_ids,
            },
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()
        raw_status = str(data.get("status") or "QUEUED")
        if raw_status not in _VALID_LIFECYCLES:
            raw_status = "QUEUED"
        return DispatchResult(command_id=str(data.get("id", "")), status=cast("Lifecycle", raw_status))

    def fetch_devices(self) -> list[dict[str, object]]:
        """Fetch raw device records for grounding (``GET .../devices``)."""
        try:
            response = self._client.get(
                f"{self._base_url}/v1/tenants/{self._tenant}/devices",
                params={"page": 1, "page_size": 100},
                headers=self._auth_headers(),
            )
            response.raise_for_status()
            payload = response.json()
        except Exception:  # noqa: BLE001 - grounding is best-effort
            return []
        items = payload.get("items", []) if isinstance(payload, dict) else []
        if not isinstance(items, list):
            return []
        return [dict(item) for item in items if isinstance(item, dict) and item.get("id")]

    def fetch_device_ids(self) -> list[dict[str, str]]:
        """Fresh device list for legacy grounding; failures degrade to []."""
        return [
            {"id": str(item.get("id", "")), "name": str(item.get("name", ""))}
            for item in self.fetch_devices()
            if item.get("id")
        ]

    def invoke_operation(
        self,
        gateway: str,
        operation: str,
        params: dict[str, object],
        *,
        auth_token: str = "",
        step_up_id: str = "",
    ) -> OperationInvokeResult:
        """Invoke a whole-gateway operation (legacy wrapper/current path)."""
        body: dict[str, object] = {"params": params, "timeout_ms": 5000}
        if step_up_id:
            body["step_up_id"] = step_up_id
        headers = {"Authorization": f"Bearer {auth_token}"} if auth_token else {}
        response = self._client.post(
            f"{self._base_url}/v1/tenants/{self._tenant}/gateways/{gateway}"
            f"/operations/{operation}/invoke",
            json=body,
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()
        result = data.get("result") if isinstance(data, dict) else None
        return OperationInvokeResult(
            task_id=str(data.get("id", "")),
            status=str(data.get("status", "")),
            operation=str(data.get("operation", operation)),
            result=result if isinstance(result, dict) else None,
        )

    def invoke_delivery(
        self,
        gateway: str,
        envelope: dict[str, object],
        *,
        auth_token: str = "",
        step_up_id: str = "",
    ) -> OperationInvokeResult:
        """Invoke ``agent.plan``/``agent.mission`` with envelope as params.

        No nested ``{"plan": ...}`` wrapper is added for new deliveries.
        """
        operation = str(envelope.get("operation") or "")
        if operation not in OPERATION_SCOPES:
            raise ValueError(f"unsupported delivery operation: {operation!r}")
        body: dict[str, object] = {"params": envelope, "timeout_ms": 5000}
        if step_up_id:
            body["step_up_id"] = step_up_id
        headers = (
            {"Authorization": f"Bearer {auth_token}"}
            if auth_token
            else self._auth_headers()
        )
        idempotency_key = str(envelope.get("idempotency_key") or "")
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        correlation = envelope.get("correlation")
        corr_value = ""
        if isinstance(correlation, dict):
            corr_value = str(
                correlation.get("run_id")
                or correlation.get("plan_id")
                or correlation.get("mission_id")
                or ""
            )
        if corr_value:
            headers["X-Correlation-Id"] = corr_value
        response = self._client.post(
            f"{self._base_url}/v1/tenants/{self._tenant}/gateways/{gateway}"
            f"/operations/{operation}/invoke",
            json=body,
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()
        result = data.get("result") if isinstance(data, dict) else None
        return OperationInvokeResult(
            task_id=str(data.get("id", "")),
            status=str(data.get("status", "")),
            operation=str(data.get("operation", operation)),
            result=result if isinstance(result, dict) else None,
        )

    def fetch_events(
        self, run_id: str, *, limit: int = 100
    ) -> list[dict[str, object]]:
        """Fetch recent edge events and filter to one run correlation."""
        try:
            response = self._client.get(
                f"{self._base_url}/v1/tenants/{self._tenant}/device-events",
                params={"limit": limit},
                headers=self._auth_headers(),
            )
            response.raise_for_status()
            payload = response.json()
        except Exception:  # noqa: BLE001 - poll degrades to no events, retries later
            return []
        if isinstance(payload, dict):
            raw = payload.get("items") or payload.get("events") or []
        else:
            raw = payload
        if not isinstance(raw, list):
            return []
        matched: list[dict[str, object]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            correlation: object = item.get("correlation")
            payload = item.get("payload")
            if not isinstance(correlation, dict) and isinstance(payload, dict):
                correlation = payload.get("correlation")
            item_run_id = (
                str(correlation.get("run_id", ""))
                if isinstance(correlation, dict)
                else str(item.get("run_id") or "")
            )
            if run_id and item_run_id and item_run_id != run_id:
                continue
            if run_id and not item_run_id:
                continue
            matched.append(dict(item))
        return matched

    def sign_blob(self, key: str) -> dict[str, object]:
        """Request one short-lived signed blob URL (never persisted)."""
        response = self._client.get(
            f"{self._base_url}/v1/tenants/{self._tenant}/blob/sign",
            params={"key": key},
            headers=self._auth_headers(),
        )
        response.raise_for_status()
        data = response.json()
        return data if isinstance(data, dict) else {}


class MockLinkDispatcher:
    """In-memory Link stand-in: records deliveries and queued events."""

    def __init__(self) -> None:
        self.sent: list[Plan] = []
        self.envelopes: list[dict[str, object]] = []
        self.operations: list[dict[str, object]] = []
        self.command_tasks: list[dict[str, object]] = []
        self.devices: list[dict[str, object]] = []
        self.events: dict[str, list[dict[str, object]]] = {}
        self.default_delivery_status = "QUEUED"
        self.default_delivery_result: dict[str, object] | None = None

    def dispatch(
        self,
        plan: Plan,
        *,
        idempotency_key: str = "",
        correlation: dict[str, str] | None = None,
        timeout_ms: int = 60_000,
    ) -> DispatchResult:
        self.sent.append(plan)
        self.command_tasks.append(
            {
                "plan_id": plan.plan_id,
                "idempotency_key": idempotency_key,
                "correlation": dict(correlation or {}),
                "timeout_ms": timeout_ms,
            }
        )
        return DispatchResult(command_id=f"cmd-{len(self.sent)}", status="QUEUED")

    def fetch_devices(self) -> list[dict[str, object]]:
        return [dict(item) for item in self.devices]

    def fetch_device_ids(self) -> list[dict[str, str]]:
        return [
            {"id": str(item.get("id", "")), "name": str(item.get("name", ""))}
            for item in self.devices
            if item.get("id")
        ]

    def invoke_operation(
        self,
        gateway: str,
        operation: str,
        params: dict[str, object],
        *,
        auth_token: str = "",
        step_up_id: str = "",
    ) -> OperationInvokeResult:
        plan_wrapper = params.get("plan")
        if operation == "agent.plan" and isinstance(plan_wrapper, dict):
            self.sent.append(Plan.model_validate(plan_wrapper))
        self.operations.append(
            {
                "gateway": gateway,
                "operation": operation,
                "params": params,
                "auth_token_present": bool(auth_token),
                "step_up_id": step_up_id,
            }
        )
        return OperationInvokeResult(
            task_id=f"op-{len(self.operations)}", status="QUEUED", operation=operation
        )

    def invoke_delivery(
        self,
        gateway: str,
        envelope: dict[str, object],
        *,
        auth_token: str = "",
        step_up_id: str = "",
    ) -> OperationInvokeResult:
        self.envelopes.append(dict(envelope))
        operation = str(envelope.get("operation") or "")
        payload = envelope.get("payload")
        if operation == "agent.plan" and isinstance(payload, dict):
            self.sent.append(Plan.model_validate(payload))
        self.operations.append(
            {
                "gateway": gateway,
                "operation": operation,
                "params": envelope,
                "auth_token_present": bool(auth_token),
                "step_up_id": step_up_id,
            }
        )
        task_id = f"op-{len(self.operations)}"
        return OperationInvokeResult(
            task_id=task_id,
            status=self.default_delivery_status,
            operation=operation,
            result=(
                dict(self.default_delivery_result)
                if self.default_delivery_result is not None
                else None
            ),
        )

    def fetch_events(
        self, run_id: str, *, limit: int = 100
    ) -> list[dict[str, object]]:
        return [dict(item) for item in self.events.get(run_id, [])][:limit]

    def queue_event(self, run_id: str, event: dict[str, object]) -> None:
        """Append one fake edge event for a run poll."""
        self.events.setdefault(run_id, []).append(dict(event))

    def sign_blob(self, key: str) -> dict[str, object]:
        return {
            "url": (
                "http://mock-link.invalid/v1/blobs/get"
                f"?key={key}&sig=mock-signature"
            ),
            "size": 0,
            "content_type": "application/octet-stream",
        }
