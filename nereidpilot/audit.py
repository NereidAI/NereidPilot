# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Audit records: legacy plan audit log and audit-event-v2 parity records.

Every invocation records correlation ids, Sage decision_id/version,
device/capability/canonical hash/risk/catalog version, wire reference
(redacted hash only), artifact references, result and timestamp — the same
fields NereidAgent records on the edge (contract §10). The legacy
``AuditRecord``/``audit_records`` table stays for ``/audit`` compatibility;
new durable run API records are written as audit-event-v2 documents.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class AuditRecord:
    """One legacy audit entry, keyed end-to-end by ``plan_id``."""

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


CORRELATION_FIELDS: tuple[str, ...] = (
    "session_id",
    "run_id",
    "work_request_id",
    "work_set_id",
    "job_id",
    "mission_id",
    "plan_id",
)


def wire_reference(
    *,
    adapter: str,
    function: str,
    method: str,
    rendered: object = None,
) -> dict[str, object]:
    """Build the redacted wire reference carrying only a payload hash.

    Full vendor payloads, headers and credentials never enter audit rows.
    """
    if rendered is None:
        digest = ""
    elif isinstance(rendered, str):
        digest = hashlib.sha256(rendered.encode("utf-8")).hexdigest()
    else:
        encoded = json.dumps(rendered, sort_keys=True, separators=(",", ":"), default=str)
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return {
        "adapter": adapter,
        "function": function,
        "method": method,
        "rendered_sha256": digest,
        "redacted": True,
    }


def build_audit_event(
    *,
    correlation: dict[str, Any] | None = None,
    tenant_id: str = "",
    session_id: str = "",
    run_id: str = "",
    work_request_id: str = "",
    work_set_id: str = "",
    job_id: str = "",
    mission_id: str = "",
    plan_id: str = "",
    step_id: str = "",
    device_id: str = "",
    tool: str = "",
    capability: str = "",
    canonical_hash: str = "",
    risk: str = "read",
    catalog_version: str = "",
    mission_version: str = "",
    decision_id: str = "",
    decision_version: int | None = None,
    token_present: bool = False,
    grant_id: str = "",
    result: str = "",
    error_code: str | None = None,
    wire: dict[str, object] | None = None,
    artifact_refs: list[dict[str, object]] | None = None,
    timestamp: str | None = None,
) -> dict[str, object]:
    """Build one audit-event-v2 document matching the shared schema.

    Explicit keyword fields override corresponding values from the
    ``correlation`` mapping; empty strings are the schema's representation
    of "not applicable" for catalog/mission versions and correlation ids.
    """
    source = correlation if isinstance(correlation, dict) else {}
    values: dict[str, str] = {}
    for field_name in CORRELATION_FIELDS:
        explicit = {
            "session_id": session_id,
            "run_id": run_id,
            "work_request_id": work_request_id,
            "work_set_id": work_set_id,
            "job_id": job_id,
            "mission_id": mission_id,
            "plan_id": plan_id,
        }[field_name]
        raw = explicit or source.get(field_name, "")
        values[field_name] = str(raw) if raw is not None else ""
    return {
        "audit_version": 2,
        "timestamp": timestamp or datetime.now(UTC).isoformat(),
        "tenant_id": tenant_id,
        **values,
        "step_id": step_id,
        "device_id": device_id,
        "tool": tool,
        "capability": capability,
        "canonical_hash": canonical_hash,
        "risk": risk,
        "catalog_version": catalog_version,
        "mission_version": mission_version,
        "decision_id": decision_id,
        "decision_version": decision_version,
        "token_present": bool(token_present),
        "grant_id": grant_id,
        "result": result,
        "error_code": error_code,
        "wire_reference": wire,
        "artifact_refs": list(artifact_refs) if artifact_refs else [],
    }
