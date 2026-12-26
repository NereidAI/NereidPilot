# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Dispatch through NereidLink northbound ``command_task``.

Pilot never calls a device directly. ``MockLinkDispatcher`` stands in
for the Link northbound API in v0.0.1; the real transport is a thin
HTTP client over the same interface.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

import httpx

from .plan import Plan

Lifecycle = Literal["QUEUED", "DELIVERED", "SUCCEEDED", "FAILED", "TIMEOUT", "NOT_CONNECTED", "EXPIRED"]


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


class LinkDispatcher(Protocol):
    """Sends a Plan through Link ``command_task``; returns lifecycle state."""

    def dispatch(self, plan: Plan) -> DispatchResult: ...

    def invoke_operation(
        self,
        gateway: str,
        operation: str,
        params: dict[str, object],
        *,
        auth_token: str = "",
        step_up_id: str = "",
    ) -> OperationInvokeResult: ...

    def fetch_device_ids(self) -> list[dict[str, str]]: ...


class HttpLinkDispatcher:
    """HTTP Link client: POST ``/v1/tenants/{tenant}/command-tasks``.

    The Plan envelope goes in ``params``; Link returns a Task (202).
    Auth is OAuth2 ``client_credentials`` against ``/v1/auth/token``
    (cached, refreshed lazily); a static ``service_token`` is kept
    only as a dev fallback. ``client`` is injectable for tests
    (httpx MockTransport).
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

    def dispatch(self, plan: Plan) -> DispatchResult:
        device_ids = sorted(
            {
                str(step.args["device_id"])
                for step in plan.steps
                if "device_id" in step.args and step.args["device_id"] not in (None, "unknown")
            }
        )
        response = self._client.post(
            f"{self._base_url}/v1/tenants/{self._tenant}/command-tasks",
            json={
                "name": plan.plan_id,
                "params": plan.model_dump(exclude_none=True),
                "timeout_ms": 60_000,
                "device_ids": device_ids,
            },
            headers=self._auth_headers(),
        )
        response.raise_for_status()
        data = response.json()
        return DispatchResult(command_id=str(data.get("id", "")), status="QUEUED")

    def fetch_device_ids(self) -> list[dict[str, str]]:
        """Fresh device list for grounding (``GET .../devices``).

        Returns ``[{"id", "name"}, ...]``; failures return an empty list
        so grounding degrades to the deterministic draft, never blocks.
        """
        try:
            response = self._client.get(
                f"{self._base_url}/v1/tenants/{self._tenant}/devices",
                params={"page": 1, "page_size": 100},
                headers=self._auth_headers(),
            )
            response.raise_for_status()
            items = response.json().get("items", [])
        except Exception:  # noqa: BLE001 - grounding is best-effort
            return []
        return [
            {"id": str(item.get("id", "")), "name": str(item.get("name", ""))}
            for item in items
            if isinstance(item, dict) and item.get("id")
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
        """Invoke a whole-gateway operation on one gateway (ADR-0035).

        Link requires a human operator principal for gateway operations:
        a machine service token is rejected with ``OPERATION_HUMAN_ONLY``.
        ``auth_token`` must therefore be a human operator token, and
        dangerous operations need a fresh ``step_up_id``.
        """
        body: dict[str, object] = {"params": params, "timeout_ms": 5000}
        if step_up_id:
            body["step_up_id"] = step_up_id
        headers = (
            {"Authorization": f"Bearer {auth_token}"} if auth_token else {}
        )
        response = self._client.post(
            f"{self._base_url}/v1/tenants/{self._tenant}/gateways/{gateway}"
            f"/operations/{operation}/invoke",
            json=body,
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()
        return OperationInvokeResult(
            task_id=str(data.get("id", "")),
            status=str(data.get("status", "")),
            operation=str(data.get("operation", operation)),
        )


class MockLinkDispatcher:
    """In-memory Link stand-in: accepts every Plan, reports QUEUED."""

    def __init__(self) -> None:
        self.sent: list[Plan] = []

    def dispatch(self, plan: Plan) -> DispatchResult:
        self.sent.append(plan)
        return DispatchResult(command_id=f"cmd-{len(self.sent)}", status="QUEUED")

    def fetch_device_ids(self) -> list[dict[str, str]]:
        return []

    def invoke_operation(
        self,
        gateway: str,
        operation: str,
        params: dict[str, object],
        *,
        auth_token: str = "",
        step_up_id: str = "",
    ) -> OperationInvokeResult:
        self.sent.append(Plan.model_validate(params["plan"]))
        return OperationInvokeResult(
            task_id=f"op-{len(self.sent)}", status="QUEUED", operation=operation
        )
