# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Planner + Sage gate + dispatch policy tests."""

from nereidpilot.dispatch import MockLinkDispatcher
from nereidpilot.planner import create_plan, draft_steps
from nereidpilot.sage import FakeSageClient

NEUTRAL_DEVICE = {
    "id": "dev-neutral-01",
    "name": "Neutral robot",
    "capabilities": ["status.battery", "locomotion.stop"],
}


def test_read_only_intent_allowed_and_dispatched() -> None:
    plan = create_plan("List devices in the warehouse", FakeSageClient())
    assert all(step.read_only for step in plan.steps)
    assert plan.sage_evaluation["result"] == "allow"


def test_write_intent_needs_confirmation_and_is_held() -> None:
    plan = create_plan(
        "Invoke locomotion.stop",
        FakeSageClient(),
        devices=[NEUTRAL_DEVICE],
    )
    assert any(not step.read_only for step in plan.steps)
    assert all(step.confirmation_required for step in plan.steps if not step.read_only)
    assert plan.sage_evaluation["result"] == "confirm_required"


def test_ungrounded_write_intent_fails_closed() -> None:
    plan = create_plan("Invoke the pump", FakeSageClient())
    assert all(step.read_only for step in plan.steps)
    assert plan.sage_evaluation["result"] == "allow"


def test_draft_defaults_to_read_only() -> None:
    steps = draft_steps("Show me the fleet")
    assert all(step.read_only for step in steps)


def test_sage_trace_ref_matches_plan_id() -> None:
    plan = create_plan("List devices", FakeSageClient())
    assert plan.sage_evaluation["trace_ref"] == f"trace/{plan.plan_id}"


def test_mock_dispatch_records_sent_plan() -> None:
    plan = create_plan("List devices", FakeSageClient())
    dispatcher = MockLinkDispatcher()
    result = dispatcher.dispatch(plan)
    assert result.status == "QUEUED"
    assert dispatcher.sent == [plan]
