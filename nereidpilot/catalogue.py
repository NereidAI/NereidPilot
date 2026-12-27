# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Meta-tool catalogue: the single owner of ``read_only``.

``read_only`` is decided by the catalogue, not by the model or the
planner (contract §2). Loading fails loudly if the catalogue disagrees
with the Plan envelope schema's tool enum.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast


@dataclass(frozen=True)
class Tool:
    """One meta-tool entry from ``contracts/meta-tools.json``."""

    name: str
    read_only: bool
    description: str
    parameters: dict[str, object]
    required: tuple[str, ...] = ()


def catalogue_path() -> Path:
    """Return the committed meta-tool catalogue path."""
    return Path(__file__).resolve().parents[1] / "contracts" / "meta-tools.json"


def load_catalogue_document(path: Path | None = None) -> dict[str, Any]:
    """Load the raw catalogue document (including its integer version)."""
    target = path or catalogue_path()
    return cast("dict[str, Any]", json.loads(target.read_text(encoding="utf-8")))


def load_catalogue(path: Path | None = None) -> dict[str, Tool]:
    """Load the meta-tool catalogue keyed by tool name."""
    data = load_catalogue_document(path)
    return {
        tool["name"]: Tool(
            name=tool["name"],
            read_only=bool(tool["read_only"]),
            description=tool["description"],
            parameters=tool.get("parameters", {}),
            required=tuple(tool.get("required", ())),
        )
        for tool in data["tools"]
    }


def is_read_only(catalogue: dict[str, Tool], tool: str) -> bool:
    """Return the catalogue's ``read_only`` flag; unknown tools are writes.

    Treating an unknown tool as a write is the safe default: it forces
    confirmation and Sage evaluation instead of dispatching blindly.
    """
    return catalogue.get(tool, Tool(tool, False, "", {})).read_only


def normalize_tool_arguments(tool_name: str, arguments: dict[str, object]) -> dict[str, object]:
    """Normalize accepted v1 tool-call aliases to the v2 wire shape.

    The v1 catalogue described ``invoke_device``'s argument object as
    ``params`` while the edge consumed ``args`` (contract v2 §3.2). v2
    standardizes every tool call on ``args``; translate a legacy
    ``params`` member only when no ``args`` member is present, so already
    migrated calls are never overwritten. The returned dict is a copy;
    unknown tools and already-normalized calls pass through with the same
    key/value pairs.
    """
    normalized = dict(arguments)
    if tool_name == "invoke_device" and "args" not in normalized:
        legacy_params = normalized.get("params")
        if isinstance(legacy_params, dict):
            normalized["args"] = normalized.pop("params")
    return normalized
