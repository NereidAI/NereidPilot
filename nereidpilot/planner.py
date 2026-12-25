# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Deterministic intent -> Plan draft.

v0.0.1 plans without a model call when no predictor is configured;
when a predictor is configured, the draft is still built from the
meta-tool catalogue, so ``read_only`` and confirmation flags can never
be invented by the model. Model-driven parameter filling is a later
slice.
"""

from __future__ import annotations

from uuid import uuid4

from .config import Predictor
from .plan import Plan, PlanStep, build_plan, step_for
from .sage import SageClient, SageEvaluation


def draft_steps(intent: str) -> list[PlanStep]:
    """Map an intent onto meta-tool steps, read-only by default.

    Write steps (``invoke_device``) appear only when the intent asks
    for an action, and always carry ``confirmation_required``.
    """
    text = intent.lower()
    if (
        "invoke" in text
        or "turn on" in text
        or "switch" in text
        or "set " in text
        or "调用" in text
        or "开启" in text
        or "打开" in text
    ):
        return [
            step_for("list_devices", {}, 1),
            step_for("invoke_device", {"device_id": "unknown", "function": "unknown"}, 2),
        ]
    if "function" in text or "功能" in text:
        return [step_for("get_device_functions", {"device_id": "unknown"}, 1)]
    if "list" in text or "device" in text or "列出" in text or "设备" in text:
        return [step_for("list_devices", {}, 1)]
    return [step_for("describe_fleet", {}, 1)]


def create_plan(
    intent: str, sage: SageClient, predictors: list[Predictor] | None = None
) -> Plan:
    """Draft a Plan, evaluate it with Sage, and pin the verdict.

    The Sage verdict is evaluated on a provisional plan, then the
    final Plan carries that verdict — dispatch must never happen for
    a Plan whose evaluation is missing or denied.
    """
    steps = draft_steps(intent)
    plan_id = f"plan-{uuid4().hex[:12]}"
    provisional = build_plan(intent, steps, _pending_evaluation(), plan_id=plan_id)
    evaluation = sage.evaluate(provisional)
    predictor = (predictors or [])[0] if predictors else None
    return build_plan(
        intent,
        steps,
        evaluation,
        predictor_id=predictor.predictor_id if predictor else None,
        plan_id=plan_id,
    )


def _pending_evaluation() -> SageEvaluation:
    return SageEvaluation(decision_id="pending", version=0, result="deny", trace_ref="")
