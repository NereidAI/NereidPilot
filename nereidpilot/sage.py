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

import httpx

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

    def evaluate(self, plan: Plan, confirmed: bool = False) -> SageEvaluation: ...


class HttpSageClient:
    """HTTP Sage client: POST ``/api/v1/sage/decisions/{id}/evaluate``.

    The decision (id + version) is pre-provisioned by NereidSage; the
    verdict lives in ``output`` and must carry ``result`` in
    ``allow | deny | confirm_required``. A verdict without ``result``
    fails closed (raises) — never treated as allow. ``client`` is
    injectable for tests (httpx MockTransport).
    """

    def __init__(
        self,
        base_url: str,
        decision_id: str,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._decision_id = decision_id
        self._client = client or httpx.Client(timeout=30.0)

    def evaluate(self, plan: Plan, confirmed: bool = False) -> SageEvaluation:
        response = self._client.post(
            f"{self._base_url}/api/v1/sage/decisions/{self._decision_id}/evaluate",
            json={
                "input": {**plan.model_dump(exclude_none=True), "confirmed": confirmed},
                "dry_run": False,
                "trace": True,
            },
        )
        response.raise_for_status()
        data = response.json()
        output = data.get("output") or {}
        if not isinstance(output, dict) or output.get("result") not in (
            "allow",
            "deny",
            "confirm_required",
        ):
            raise ValueError(f"sage decision {self._decision_id} returned no verdict")
        return SageEvaluation(
            decision_id=str(data.get("id", self._decision_id)),
            version=int(data.get("version", 0)),
            result=output["result"],
            trace_ref=str(output.get("trace_ref", "")),
        )


class FakeSageClient:
    """Deterministic Sage stand-in for v0.0.1 and tests.

    Read-only Plans are allowed; write Plans require confirmation;
    Plans exceeding the edge bound (``max_steps > 3``) are denied.
    """

    def __init__(self, version: int = 1) -> None:
        self.version = version
        self._counter = 0

    def evaluate(self, plan: Plan, confirmed: bool = False) -> SageEvaluation:
        self._counter += 1
        if plan.constraints.max_steps > 3:
            result: Result = "deny"
        elif any(not step.read_only for step in plan.steps) and not confirmed:
            result = "confirm_required"
        else:
            result = "allow"
        return SageEvaluation(
            decision_id=f"sage-dec-{self._counter}",
            version=self.version,
            result=result,
            trace_ref=f"trace/{plan.plan_id}",
        )
