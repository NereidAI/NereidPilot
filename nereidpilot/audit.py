# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Audit log with ``plan_id`` correlation (contract §6).

Every invocation records plan_id, Sage decision_id + version,
device_id, confirmation-token presence, result, and timestamp —
the same fields NereidAgent records on the edge.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass(frozen=True)
class AuditRecord:
    """One audit entry, keyed end-to-end by ``plan_id``."""

    plan_id: str
    decision_id: str
    decision_version: int
    device_id: str | None
    confirmation_token_present: bool
    result: str
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


class AuditLog:
    """Append-only in-memory audit log for v0.0.1."""

    def __init__(self) -> None:
        self.records: list[AuditRecord] = []

    def record(self, record: AuditRecord) -> AuditRecord:
        """Append a record and return it."""
        self.records.append(record)
        return record
