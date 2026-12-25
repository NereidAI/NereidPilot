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

from .plan import Plan

Lifecycle = Literal["QUEUED", "DELIVERED", "SUCCEEDED", "FAILED", "TIMEOUT", "NOT_CONNECTED", "EXPIRED"]


@dataclass(frozen=True)
class DispatchResult:
    """Delivery truth for a Plan, from the Link command lifecycle."""

    command_id: str
    status: Lifecycle


class LinkDispatcher(Protocol):
    """Sends a Plan through Link ``command_task``; returns lifecycle state."""

    def dispatch(self, plan: Plan) -> DispatchResult: ...


class MockLinkDispatcher:
    """In-memory Link stand-in: accepts every Plan, reports QUEUED."""

    def __init__(self) -> None:
        self.sent: list[Plan] = []

    def dispatch(self, plan: Plan) -> DispatchResult:
        self.sent.append(plan)
        return DispatchResult(command_id=f"cmd-{len(self.sent)}", status="QUEUED")
