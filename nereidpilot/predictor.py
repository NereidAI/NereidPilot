# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Predictor-driven planning over an OpenAI-compatible endpoint.

The model only ever proposes meta-tool calls; ``read_only`` and
``confirmation_required`` are derived from the catalogue by
``step_for()``, and every device-scoped step is grounded against fresh
discovery and the versioned capability catalog with the same validator
used by the planner. Any transport, parse or grounding failure falls back
to the deterministic grounded draft in ``planner`` — a model outage must
not block planning and a model can never fabricate devices/capabilities.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import httpx

from .capabilities import capability_summary_text
from .catalogue import load_catalogue, normalize_tool_arguments
from .grounding import (
    Discovery,
    GroundingError,
    discovery_from_device_list,
    ground_steps,
)
from .plan import step_for

if TYPE_CHECKING:
    from .config import Predictor
    from .plan import PlanStep


class PredictorClient:
    """OpenAI-compatible chat client bound to one predictor entry."""

    def __init__(self, predictor: Predictor, client: httpx.Client | None = None) -> None:
        self.predictor = predictor
        self._client = client or httpx.Client(
            base_url=predictor.base_url.rstrip("/"),
            timeout=predictor.timeout_seconds,
            headers={"Authorization": f"Bearer {predictor.api_key}"} if predictor.api_key else {},
        )

    def test_connection(self) -> dict[str, object]:
        """Ping the endpoint with a minimal chat call; report latency."""
        import time

        started = time.monotonic()
        try:
            response = self._client.post(
                "/chat/completions",
                json={
                    "model": self.predictor.model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                },
            )
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001 - report, never raise
            return {
                "ok": False,
                "model": self.predictor.model,
                "latency_ms": int((time.monotonic() - started) * 1000),
                "error": str(exc),
            }
        return {
            "ok": True,
            "model": self.predictor.model,
            "latency_ms": int((time.monotonic() - started) * 1000),
        }

    def draft_steps(
        self,
        intent: str,
        devices: list[dict[str, object]] | None = None,
        discovery: Discovery | None = None,
    ) -> list[PlanStep] | None:
        """Ask the model for tool calls; ``None`` means fall back."""
        active_discovery = discovery or discovery_from_device_list(devices)
        system_prompt = (
            "Plan intents with the five meta-tool calls only. Return all "
            "required tool calls in one response. Read capabilities use "
            "query_device; write/stop/media capabilities use invoke_device. "
            "Every device_id, capability and parameter must come from the "
            "discovered devices and the versioned capability catalog. "
            "Never invent a device id or capability.\n"
            "Capability catalog (single source of truth):\n"
            f"{capability_summary_text()}"
        )
        if active_discovery.devices:
            listing = ", ".join(
                f"{item.device_id} ({item.name}; capabilities: "
                f"{','.join(item.capabilities) or 'none'})"
                for item in active_discovery.devices.values()
            )
            system_prompt += (
                f"\nKnown discovered devices: {listing}. "
                "Choose device_id only from this list and only for advertised capabilities."
            )
        try:
            response = self._client.post(
                "/chat/completions",
                json={
                    "model": self.predictor.model,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": intent},
                    ],
                    "tools": _tools_payload(),
                    "tool_choice": "auto",
                },
            )
            response.raise_for_status()
            message = response.json()["choices"][0]["message"]
        except Exception:  # noqa: BLE001 - model outage falls back, never blocks
            return None
        calls = message.get("tool_calls") or []
        if not calls:
            return None
        catalogue = load_catalogue()
        steps: list[PlanStep] = []
        for index, call in enumerate(calls[: self.predictor.max_steps], start=1):
            function = call.get("function", {})
            if function.get("name") not in catalogue:
                return None
            try:
                args = json.loads(function.get("arguments") or "{}")
            except ValueError:
                return None
            if not isinstance(args, dict):
                return None
            args = normalize_tool_arguments(str(function["name"]), args)
            steps.append(step_for(str(function["name"]), args, index))
        try:
            ground_steps(steps, active_discovery)
        except GroundingError:
            return None
        return steps or None


def _tools_payload() -> list[dict[str, object]]:
    """Meta-tool catalogue rendered as OpenAI function definitions."""
    return [
        {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": {
                    "type": "object",
                    "properties": tool.parameters,
                    "required": list(tool.required),
                    "additionalProperties": False,
                },
            },
        }
        for tool in load_catalogue().values()
    ]
