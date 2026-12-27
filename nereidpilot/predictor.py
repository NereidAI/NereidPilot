# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0

"""Predictor-driven planning over an OpenAI-compatible endpoint.

The model only ever proposes meta-tool calls; ``read_only`` and
``confirmation_required`` are derived from the catalogue by
``step_for()``, so a model can never redefine what counts as a write.
Any transport or parse failure falls back to the deterministic draft
in ``planner.draft_steps`` — a model outage must not block planning.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import httpx

from .catalogue import load_catalogue, normalize_tool_arguments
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
        self, intent: str, devices: list[dict[str, str]] | None = None
    ) -> list[PlanStep] | None:
        """Ask the model for tool calls; ``None`` means fall back.

        ``devices`` is the fresh Link device list; when given, the
        model must pick ``device_id`` from it, and any
        ``invoke_device`` step naming an unknown id falls back.
        """
        system_prompt = (
            "Plan intents with meta-tool calls only. Return all "
            "required tool calls in one response. For writes, call "
            "list_devices AND invoke_device together (invoke_device "
            "needs device_id and function filled from the intent)."
        )
        if devices:
            listing = ", ".join(
                f"{d['id']} ({d.get('name', '')})" for d in devices
            )
            system_prompt += (
                f" Known devices (fresh from Link): {listing}. "
                "Choose device_id only from this list."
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
        if devices and any(
            step.tool == "invoke_device"
            and step.args.get("device_id") not in {d["id"] for d in devices}
            for step in steps
        ):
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
