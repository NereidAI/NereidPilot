# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""NereidSage gate: every Plan is evaluated before dispatch.

The production client talks to NereidSage over HTTP; ``FakeSageClient``
is the deterministic stand-in used until that contract lands, and in
tests. Both return the same verdict shape pinned to a decision version.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    from .plan import Plan

Result = Literal["allow", "deny", "confirm_required"]


@dataclass(frozen=True)
class SageEvaluation:
    """Sage verdict for one Plan, pinned to a decision version."""

    decision_id: str
    version: int
    result: Result
    trace_ref: str

    def as_dict(self) -> dict[str, object]:
        """Render as the ``sage_evaluation`` object of the Plan envelope."""
        return {
            "decision_id": self.decision_id,
            "version": self.version,
            "result": self.result,
            "trace_ref": self.trace_ref,
        }


class SageClient(Protocol):
    """Evaluates a Plan before dispatch; never dispatches itself."""

    def evaluate(self, plan: Plan) -> SageEvaluation: ...


class FakeSageClient:
    """Deterministic Sage stand-in for v0.0.1 and tests.

    Read-only Plans are allowed; write Plans require confirmation;
    Plans exceeding the edge bound (``max_steps > 3``) are denied.
    """

    def __init__(self, version: int = 1) -> None:
        self.version = version
        self._counter = 0

    def evaluate(self, plan: Plan) -> SageEvaluation:
        self._counter += 1
        if plan.constraints.max_steps > 3:
            result: Result = "deny"
        elif any(not step.read_only for step in plan.steps):
            result = "confirm_required"
        else:
            result = "allow"
        return SageEvaluation(
            decision_id=f"sage-dec-{self._counter}",
            version=self.version,
            result=result,
            trace_ref=f"trace/{plan.plan_id}",
        )
