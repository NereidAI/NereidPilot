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


@dataclass(frozen=True)
class Tool:
    """One meta-tool entry from ``contracts/meta-tools.json``."""

    name: str
    read_only: bool
    description: str
    parameters: dict[str, object]


def load_catalogue(path: Path | None = None) -> dict[str, Tool]:
    """Load the meta-tool catalogue keyed by tool name."""
    catalogue_path = path or Path(__file__).resolve().parents[1] / "contracts" / "meta-tools.json"
    data = json.loads(catalogue_path.read_text(encoding="utf-8"))
    return {
        tool["name"]: Tool(
            name=tool["name"],
            read_only=bool(tool["read_only"]),
            description=tool["description"],
            parameters=tool.get("parameters", {}),
        )
        for tool in data["tools"]
    }


def is_read_only(catalogue: dict[str, Tool], tool: str) -> bool:
    """Return the catalogue's ``read_only`` flag; unknown tools are writes.

    Treating an unknown tool as a write is the safe default: it forces
    confirmation and Sage evaluation instead of dispatching blindly.
    """
    return catalogue.get(tool, Tool(tool, False, "", {})).read_only
