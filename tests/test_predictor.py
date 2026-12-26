# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Predictor client: tool-call parsing and deterministic fallback."""

import httpx

from nereidpilot.config import Predictor
from nereidpilot.planner import create_plan
from nereidpilot.predictor import PredictorClient
from nereidpilot.sage import FakeSageClient


def _client(handler: object) -> PredictorClient:
    predictor = Predictor(predictor_id="p1", base_url="http://model.test", model="m1")
    return PredictorClient(
        predictor,
        client=httpx.Client(
            base_url=predictor.base_url, transport=httpx.MockTransport(handler)
        ),  # type: ignore[arg-type]
    )


def _tool_calls_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {
                        "tool_calls": [
                            {
                                "function": {
                                    "name": "invoke_device",
                                    "arguments": '{"device_id": "pump-1", "function": "start"}',
                                }
                            }
                        ]
                    }
                }
            ]
        },
    )


def test_predictor_tool_calls_become_steps() -> None:
    steps = _client(lambda request: _tool_calls_response()).draft_steps("start the pump")
    assert steps is not None
    assert steps[0].tool == "invoke_device"
    assert steps[0].read_only is False
    assert steps[0].confirmation_required is True


def test_predictor_unknown_tool_falls_back() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "tool_calls": [
                                {"function": {"name": "explode", "arguments": "{}"}}
                            ]
                        }
                    }
                ]
            },
        )

    assert _client(handler).draft_steps("do it") is None


def test_predictor_http_error_falls_back() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={})

    assert _client(handler).draft_steps("do it") is None


def test_create_plan_uses_predictor_and_still_gates() -> None:
    plan = create_plan(
        "start the pump",
        FakeSageClient(),
        [Predictor(predictor_id="p1", base_url="http://model.test", model="m1")],
        _client(lambda request: _tool_calls_response()),
    )
    assert plan.steps[0].tool == "invoke_device"
    assert plan.sage_evaluation["result"] == "confirm_required"
    assert plan.model == {"predictor_id": "p1", "endpoint_class": "cloud"}
