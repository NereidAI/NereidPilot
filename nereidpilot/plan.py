# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Plan envelope: the only object the edge accepts from the cloud.

Validation is done against ``contracts/plan-envelope.schema.json`` at
build time, so a Plan that leaves Pilot always satisfies the contract
that NereidAgent implements (contract §1).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .catalogue import load_catalogue
from .sage import SageEvaluation


class PlanStep(BaseModel):
    """One ordered step of a Plan; ``read_only`` comes from the catalogue."""

    model_config = ConfigDict(frozen=True)

    step_id: str
    tool: str
    args: dict[str, object] = Field(default_factory=dict)
    read_only: bool
    confirmation_required: bool


class Constraints(BaseModel):
    """Edge bounds attached to every Plan (contract §1)."""

    model_config = ConfigDict(frozen=True)

    max_steps: int = Field(le=3)
    deadline: str
    local_model_only: Literal[True] = True


class Plan(BaseModel):
    """A Plan envelope, validated against the contract schema."""

    model_config = ConfigDict(frozen=True)

    plan_id: str
    schema_version: Literal[1] = 1
    issued_by: Literal["nereidpilot"] = "nereidpilot"
    sage_evaluation: dict[str, object]
    steps: list[PlanStep] = Field(min_length=1)
    constraints: Constraints
    model: dict[str, object] | None = None


def _schema() -> dict[str, object]:
    path = Path(__file__).resolve().parents[1] / "contracts" / "plan-envelope.schema.json"
    return cast("dict[str, object]", json.loads(path.read_text(encoding="utf-8")))


def build_plan(
    intent: str,
    steps: list[PlanStep],
    evaluation: SageEvaluation,
    predictor_id: str | None = None,
    endpoint_class: Literal["cloud", "local"] = "cloud",
    max_steps: int = 3,
    plan_id: str | None = None,
) -> Plan:
    """Assemble and validate a Plan envelope.

    Raises ``ValueError`` if the envelope violates the contract schema
    or if a step's ``read_only`` flag disagrees with the catalogue —
    the model never gets to redefine what counts as a write.
    """
    from jsonschema import Draft202012Validator

    catalogue = load_catalogue()
    for step in steps:
        if step.read_only != catalogue[step.tool].read_only:
            raise ValueError(f"step {step.step_id}: read_only disagrees with catalogue for {step.tool}")
        if not step.read_only and not step.confirmation_required:
            raise ValueError(f"step {step.step_id}: write step requires confirmation_required")

    deadline = datetime.now(UTC) + timedelta(hours=1)
    plan = Plan(
        plan_id=plan_id or f"plan-{uuid4().hex[:12]}",
        sage_evaluation=evaluation.as_dict(),
        steps=steps,
        constraints=Constraints(max_steps=max_steps, deadline=deadline.isoformat()),
        model=(
            {"predictor_id": predictor_id, "endpoint_class": endpoint_class}
            if predictor_id
            else None
        ),
    )
    errors = sorted(
        Draft202012Validator(_schema()).iter_errors(plan.model_dump(exclude_none=True)),
        key=str,
    )
    if errors:
        raise ValueError(f"Plan violates contract schema: {errors[0].message}")
    return plan


def step_for(tool: str, args: dict[str, object], index: int) -> PlanStep:
    """Build one step, deriving ``read_only`` from the catalogue."""
    read_only = load_catalogue()[tool].read_only
    return PlanStep(
        step_id=f"step-{index}",
        tool=tool,
        args=args,
        read_only=read_only,
        confirmation_required=not read_only,
    )
