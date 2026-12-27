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
    schema_version: Literal[1, 2] = 2
    issued_by: Literal["nereidpilot"] = "nereidpilot"
    capability_catalog: str | None = None
    catalog_version: str | None = None
    sage_evaluation: dict[str, object]
    steps: list[PlanStep] = Field(min_length=1)
    constraints: Constraints
    model: dict[str, object] | None = None


CONTRACTS_DIR = Path(__file__).resolve().parents[1] / "contracts"


def _schema_for_version(version: int) -> dict[str, object]:
    """Load the normative JSON Schema for a declared Plan major version.

    Version 1 is the frozen stored-Plan target; version 2 is latest.
    """
    name = "plan-envelope-v1.schema.json" if version == 1 else "plan-envelope.schema.json"
    return cast("dict[str, object]", json.loads((CONTRACTS_DIR / name).read_text(encoding="utf-8")))


def validate_plan_envelope(payload: dict[str, object]) -> None:
    """Validate a stored or inbound Plan against its declared schema major.

    ``schema_version`` 1 validates against the frozen v1 file so historical
    Plans keep validating; 2 validates against latest. Unknown major versions
    are rejected (contract §13: the edge rejects unknown majors).
    """
    from jsonschema import Draft202012Validator

    version = payload.get("schema_version")
    if version == 1:
        schema = _schema_for_version(1)
    elif version == 2:
        schema = _schema_for_version(2)
    else:
        raise ValueError(f"unsupported plan schema_version: {version!r}")
    errors = sorted(
        Draft202012Validator(schema).iter_errors(payload),
        key=lambda error: list(error.absolute_path),
    )
    if errors:
        raise ValueError(f"Plan violates v{version} contract schema: {errors[0].message}")


def build_plan(
    intent: str,
    steps: list[PlanStep],
    evaluation: SageEvaluation,
    predictor_id: str | None = None,
    endpoint_class: Literal["cloud", "local"] = "cloud",
    max_steps: int = 3,
    plan_id: str | None = None,
    capability_catalog: str | None = None,
    catalog_version: str | None = None,
) -> Plan:
    """Assemble and validate a Plan envelope.

    Raises ``ValueError`` if the envelope violates the contract schema,
    if a step's ``read_only`` flag disagrees with the catalogue, or if a
    capability step violates the typed capability catalog. Device grounding
    against live discovery is enforced by the planner/worker path; the
    envelope builder still validates capability, risk and flags fail-closed.
    """
    from .grounding import GroundingError, ground_step

    del intent
    for step in steps:
        try:
            ground_step(step, discovery=None, require_discovery=False)
        except GroundingError as exc:
            raise ValueError(str(exc)) from exc

    deadline = datetime.now(UTC) + timedelta(hours=1)
    plan = Plan(
        plan_id=plan_id or f"plan-{uuid4().hex[:12]}",
        sage_evaluation=evaluation.as_dict(),
        steps=steps,
        constraints=Constraints(max_steps=max_steps, deadline=deadline.isoformat()),
        capability_catalog=capability_catalog,
        catalog_version=catalog_version,
        model=(
            {"predictor_id": predictor_id, "endpoint_class": endpoint_class}
            if predictor_id
            else None
        ),
    )
    validate_plan_envelope(plan.model_dump(exclude_none=True))
    return plan


def step_for(
    tool: str, args: dict[str, object], index: int, step_id: str | None = None
) -> PlanStep:
    """Build one step, deriving ``read_only`` from the catalogue."""
    read_only = load_catalogue()[tool].read_only
    return PlanStep(
        step_id=step_id or f"step-{index}",
        tool=tool,
        args=args,
        read_only=read_only,
        confirmation_required=not read_only,
    )
