# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Predictor list configuration.

Model access is resolved only from a configured predictor list
(OpenAI-compatible endpoints). No hard-coded endpoint is allowed here;
an empty list means the deterministic planner runs without a model call.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Predictor:
    """One entry in the configured predictor list."""

    predictor_id: str
    base_url: str
    model: str
    protocol: str = "openai"
    tool_calling: bool = True
    timeout_seconds: float = 30.0
    max_steps: int = 3
    api_key: str = ""


def load_predictors(env: dict[str, str] | None = None) -> list[Predictor]:
    """Load predictors from ``NEREIDPILOT_PREDICTORS`` (JSON list).

    Returns an empty list when unset; callers must then plan
    deterministically and must not invent an endpoint.
    """
    raw = (env or os.environ).get("NEREIDPILOT_PREDICTORS", "").strip()
    if not raw:
        return []
    data = json.loads(raw)
    return [
        Predictor(
            predictor_id=item["predictor_id"],
            base_url=item["base_url"],
            model=item["model"],
            protocol=item.get("protocol", "openai"),
            tool_calling=item.get("tool_calling", True),
            timeout_seconds=float(item.get("timeout_seconds", 30.0)),
            max_steps=int(item.get("max_steps", 3)),
            api_key=str(item.get("api_key", "")),
        )
        for item in data
    ]
