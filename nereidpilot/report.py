# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Domain-neutral run report builder.

Reports contain run identity/status, correlation, per-step/tool-call
outcomes, decision references, artifact references (id/hash/kind/size),
aggregate counts, timing and a result code. No patrol-specific column,
route or renderer exists; a capability-query profile is just a generic run
whose tool-call outcomes hold query results. Empty collections are always
``[]``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .agent_models import RunRecord, StepRecord, ToolCallRecord


def _artifact_refs(
    steps: list[StepRecord], tool_calls: list[ToolCallRecord]
) -> list[dict[str, object]]:
    artifacts: list[dict[str, object]] = []
    seen: set[str] = set()
    records: list[StepRecord | ToolCallRecord] = [*steps, *tool_calls]
    for record in records:
        for raw in record.artifact_refs:
            if not isinstance(raw, dict):
                continue
            artifact_id = str(raw.get("artifact_id") or raw.get("id") or "")
            reference = str(raw.get("ref") or raw.get("reference") or "")
            marker = artifact_id or reference
            if not marker or marker in seen:
                continue
            seen.add(marker)
            raw_size = raw.get("size_bytes")
            size_bytes = (
                int(raw_size)
                if isinstance(raw_size, (int, float, str))
                and not isinstance(raw_size, bool)
                else 0
            )
            artifacts.append(
                {
                    "artifact_id": artifact_id,
                    "sha256": str(raw.get("sha256") or ""),
                    "kind": str(raw.get("kind") or ""),
                    "size_bytes": size_bytes,
                    "content_type": str(raw.get("content_type") or ""),
                    "ref": reference,
                }
            )
    return artifacts


def _duration_ms(run: RunRecord) -> int:
    if not run.started_at or not run.completed_at:
        return 0
    try:
        started = datetime.fromisoformat(run.started_at)
        completed = datetime.fromisoformat(run.completed_at)
        return max(int((completed - started).total_seconds() * 1000), 0)
    except ValueError:
        return 0


def build_run_report(
    run: RunRecord,
    steps: list[StepRecord],
    tool_calls: list[ToolCallRecord],
    *,
    status: str | None = None,
    result_code: str | None = None,
    error_code: str | None = None,
    error_detail: str | None = None,
    generated_at: str | None = None,
) -> dict[str, object]:
    """Build the durable generic report for one run."""
    final_status = status or run.status
    final_result_code = result_code or run.result_code or final_status
    artifacts = _artifact_refs(steps, tool_calls)
    capability_results: list[dict[str, object]] = [
        {
            "device_id": call.device_id,
            "capability": call.capability,
            "status": call.status,
            "canonical_hash": call.canonical_hash,
            "result": call.result or {},
            "error_code": call.error_code,
            "artifact_refs": list(call.artifact_refs),
        }
        for call in tool_calls
        if call.capability
    ]
    decision_refs: list[dict[str, object]] = []
    seen_decisions: set[str] = set()
    for call in tool_calls:
        if call.decision_id and call.decision_id not in seen_decisions:
            seen_decisions.add(call.decision_id)
            decision_refs.append(
                {
                    "decision_id": call.decision_id,
                    "decision_version": call.decision_version,
                    "tool": call.tool,
                    "capability": call.capability,
                }
            )
    if run.decision_id and run.decision_id not in seen_decisions:
        decision_refs.append(
            {
                "decision_id": run.decision_id,
                "decision_version": run.decision_version,
                "tool": "",
                "capability": "",
            }
        )
    return {
        "report_version": "nereid.run-report/v1",
        "run_id": run.run_id,
        "session_id": run.session_id,
        "application_id": run.application_id,
        "status": final_status,
        "result_code": final_result_code,
        "error_code": error_code if error_code is not None else run.error_code,
        "error_detail": (
            error_detail if error_detail is not None else run.error_detail
        ),
        "correlation": run.correlation(),
        "plan_id": run.plan_id,
        "plan_ids": list(run.plan_ids),
        "decision_refs": decision_refs,
        "steps": [step.to_dict() for step in steps],
        "tool_calls": [call.to_dict() for call in tool_calls],
        "capability_results": capability_results,
        "artifacts": artifacts,
        "counts": {
            "steps_total": len(steps),
            "steps_succeeded": sum(1 for step in steps if step.status == "succeeded"),
            "steps_failed": sum(1 for step in steps if step.status == "failed"),
            "tool_calls_total": len(tool_calls),
            "tool_calls_succeeded": sum(
                1 for call in tool_calls if call.status == "succeeded"
            ),
            "artifacts_total": len(artifacts),
        },
        "timing": {
            "created_at": run.created_at,
            "started_at": run.started_at or "",
            "completed_at": run.completed_at or "",
            "duration_ms": _duration_ms(run),
        },
        "generated_at": generated_at or datetime.now(UTC).isoformat(),
    }


def report_artifacts(report: dict[str, Any] | None) -> list[dict[str, object]]:
    """Return the report's artifact references, always a list."""
    if not isinstance(report, dict):
        return []
    raw = report.get("artifacts")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]
