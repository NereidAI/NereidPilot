# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""HTTP clients for Sage / Link, exercised via httpx MockTransport."""

import httpx

from nereidpilot.dispatch import HttpLinkDispatcher
from nereidpilot.plan import Plan, PlanStep
from nereidpilot.sage import HttpSageClient


def _plan() -> Plan:
    return Plan(
        plan_id="plan-1",
        sage_evaluation={
            "decision_id": "sage-dec-1",
            "version": 1,
            "result": "allow",
            "trace_ref": "trace/plan-1",
        },
        steps=[
            PlanStep(
                step_id="s1", tool="list_devices", read_only=True, confirmation_required=False
            )
        ],
        constraints={
            "max_steps": 3,
            "deadline": "2026-12-25T00:00:00Z",
            "local_model_only": True,
        },
    )


def test_http_sage_client_evaluate() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/sage/decisions/dec-1/evaluate"
        return httpx.Response(
            200,
            json={
                "id": "dec-1",
                "version": 2,
                "output": {"result": "allow", "trace_ref": "trace/plan-1"},
            },
        )

    client = HttpSageClient(
        "http://sage.test", "dec-1", client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    evaluation = client.evaluate(_plan())
    assert evaluation.decision_id == "dec-1"
    assert evaluation.version == 2
    assert evaluation.result == "allow"


def test_http_link_dispatcher_command_task() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/tenants/t1/command-tasks"
        return httpx.Response(202, json={"id": "task-42", "status": "QUEUED"})

    dispatcher = HttpLinkDispatcher(
        "http://link.test",
        "t1",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    result = dispatcher.dispatch(_plan())
    assert result.command_id == "task-42"
    assert result.status == "QUEUED"


def test_http_link_dispatcher_fetch_device_ids() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/tenants/t1/devices"
        return httpx.Response(
            200,
            json={"items": [{"id": "dev-1", "name": "Pump"}, {"id": "dev-2"}]},
        )

    dispatcher = HttpLinkDispatcher(
        "http://link.test",
        "t1",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert dispatcher.fetch_device_ids() == [
        {"id": "dev-1", "name": "Pump"},
        {"id": "dev-2", "name": ""},
    ]


def test_http_link_dispatcher_machine_token_cached() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/auth/token":
            calls.append("token")
            return httpx.Response(
                200,
                json={"access_token": "tok-1", "token_type": "Bearer", "expires_in": 3600},
            )
        assert request.headers["authorization"] == "Bearer tok-1"
        return httpx.Response(202, json={"id": "task-9"})

    dispatcher = HttpLinkDispatcher(
        "http://link.test",
        "t1",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        client_id="pilot",
        client_secret="secret",
    )
    dispatcher.dispatch(_plan())
    dispatcher.dispatch(_plan())
    assert calls == ["token"]  # cached, not exchanged twice


def test_http_link_dispatcher_invoke_operation() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert (
            request.url.path
            == "/v1/tenants/t1/gateways/gw-1/operations/agent.plan/invoke"
        )
        assert request.headers["authorization"] == "Bearer human-token"
        return httpx.Response(
            200,
            json={"id": "op-task-7", "status": "QUEUED", "operation": "agent.plan"},
        )

    dispatcher = HttpLinkDispatcher(
        "http://link.test",
        "t1",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    result = dispatcher.invoke_operation(
        "gw-1",
        "agent.plan",
        {"plan": _plan().model_dump(exclude_none=True)},
        auth_token="human-token",
    )
    assert result.task_id == "op-task-7"
    assert result.status == "QUEUED"
    assert result.operation == "agent.plan"
