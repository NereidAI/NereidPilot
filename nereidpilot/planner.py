# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Grounded deterministic intent/work-request -> Plan draft.

The planner never emits a fabricated device id or capability. When no
model is configured, generic meta-tools (``describe_fleet``,
``list_devices``, ``get_device_functions``) and capabilities explicitly
named from the versioned catalog are grounded against fresh Fleet/Link
discovery. Structured ``work_request`` capability requests are expanded
across discovered devices; write requests need a single grounded target
(explicit id filter verified against discovery or Fleet's allocator).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from uuid import uuid4

from .capabilities import (
    all_capabilities,
    combined_catalog_version,
    find_capability,
    load_standard_catalogs,
)
from .config import Predictor
from .grounding import (
    Discovery,
    GroundedStep,
    GroundingError,
    capability_request_items,
    discovery_from_device_list,
    ground_step,
    ground_steps,
)
from .plan import Plan, PlanStep, build_plan, step_for
from .sage import SageClient, SageEvaluation, call_sage_evaluate

if TYPE_CHECKING:
    from .predictor import PredictorClient


def _text_matches_device(text: str, device_id: str, name: str) -> bool:
    lowered = text.lower()
    return device_id.lower() in lowered or (bool(name) and name.lower() in lowered)


def _delta_steps_for_intent(intent: str, discovery: Discovery | None) -> list[PlanStep]:
    """Build catalog-driven steps for capability ids or meta-tool intents."""
    text = intent.lower()
    catalogs = load_standard_catalogs()
    grounded: list[GroundedStep] = []
    devices = discovery.devices if discovery else {}
    for capability_id, capability in sorted(all_capabilities(catalogs).items()):
        if capability_id.lower() not in text:
            continue
        if not capability.callable or capability.forbidden_in_steps:
            continue
        if capability.tool not in {"query_device", "invoke_device"}:
            continue
        candidates = [
            device
            for device in devices.values()
            if capability_id in device.capabilities
        ]
        explicit = [
            device
            for device in candidates
            if _text_matches_device(text, device.device_id, device.name)
        ]
        if explicit:
            candidates = explicit
        if capability.tool == "query_device":
            for device in candidates[:3]:
                raw = step_for(
                    "query_device",
                    {"device_id": device.device_id, "capability": capability_id, "args": {}},
                    len(grounded) + 1,
                )
                try:
                    grounded.append(ground_step(raw, discovery, catalogs))
                except GroundingError:
                    continue
        elif len(candidates) == 1:
            # Only zero-arg/default-only writes can be drafted without model
            # parameter filling; required parameters keep the fallback neutral.
            if any(spec.required for spec in capability.parameters.values()):
                continue
            raw = step_for(
                "invoke_device",
                {"device_id": candidates[0].device_id, "function": capability_id, "args": {}},
                len(grounded) + 1,
            )
            try:
                grounded.append(ground_step(raw, discovery, catalogs))
            except GroundingError:
                continue
    if grounded:
        return [item.to_plan_step() for item in grounded]

    lower = text
    if "function" in lower or "功能" in lower:
        matched = [
            device
            for device in devices.values()
            if _text_matches_device(lower, device.device_id, device.name)
        ]
        if len(matched) == 1:
            raw = step_for(
                "get_device_functions",
                {"device_id": matched[0].device_id},
                1,
            )
            try:
                return [ground_step(raw, discovery, catalogs).to_plan_step()]
            except GroundingError:
                pass
    if "list" in lower or "device" in lower or "列出" in lower or "设备" in lower:
        return [step_for("list_devices", {}, 1)]
    return [step_for("describe_fleet", {}, 1)]


def draft_grounded_for_work_request(
    work_request: dict[str, Any] | None,
    discovery: Discovery | None,
    allocation: dict[str, Any] | None = None,
    *,
    step_offset: int = 0,
) -> list[GroundedStep]:
    """Expand structured capability requests into grounded steps.

    Raises ``GroundingError`` when a requested capability is unknown or
    cannot be grounded; no silent fallback to fabricated raw commands.
    """
    if not isinstance(work_request, dict):
        return []
    desired = work_request.get("desired")
    raw_lists_present = False
    if isinstance(desired, dict):
        for key in ("capabilities", "queries", "actions"):
            value = desired.get(key)
            if isinstance(value, list) and value:
                raw_lists_present = True
    items = capability_request_items(work_request)
    if raw_lists_present and not items:
        raise GroundingError("structured capability request has no valid capability ids")
    if not items:
        return []
    catalogs = load_standard_catalogs()
    devices = discovery.devices if discovery else {}
    selected_device = ""
    if isinstance(allocation, dict):
        selected_device = str(allocation.get("selected_device_id") or "")
    grounded: list[GroundedStep] = []
    for item in items:
        capability_id = str(item["capability"])
        try:
            capability = find_capability(capability_id, catalogs)
        except ValueError as exc:
            raise GroundingError(f"unknown capability {capability_id!r}") from exc
        if not capability.callable or capability.forbidden_in_steps:
            raise GroundingError(
                f"capability {capability_id!r} is not callable in Plan/Mission steps"
            )
        if capability.tool not in {"query_device", "invoke_device"}:
            raise GroundingError(f"capability {capability_id!r} has no meta-tool mapping")
        item_device = str(item.get("device_id") or "")
        candidates = [
            device for device in devices.values() if capability_id in device.capabilities
        ]
        if item_device:
            if item_device not in devices:
                raise GroundingError(f"device {item_device!r} is not discovered")
            if item_device not in {device.device_id for device in candidates}:
                raise GroundingError(
                    f"device {item_device!r} does not advertise {capability_id!r}"
                )
            targets = [devices[item_device]]
        elif capability.tool == "query_device":
            targets = candidates
        elif selected_device:
            if selected_device not in devices:
                raise GroundingError(
                    f"allocator selected unknown device {selected_device!r}"
                )
            if selected_device not in {device.device_id for device in candidates}:
                raise GroundingError(
                    f"allocated device {selected_device!r} does not advertise "
                    f"{capability_id!r}"
                )
            targets = [devices[selected_device]]
        elif len(candidates) == 1:
            targets = candidates
        else:
            raise GroundingError(
                f"write capability {capability_id!r} needs a deterministic allocation "
                f"or explicit discovered device filter"
            )
        if not targets:
            raise GroundingError(f"no discovered device advertises {capability_id!r}")
        raw_args = item.get("args")
        params = dict(raw_args) if isinstance(raw_args, dict) else {}
        for device in targets:
            index = step_offset + len(grounded) + 1
            if capability.tool == "query_device":
                raw = step_for(
                    "query_device",
                    {
                        "device_id": device.device_id,
                        "capability": capability_id,
                        "args": params,
                    },
                    index,
                )
            else:
                raw = step_for(
                    "invoke_device",
                    {
                        "device_id": device.device_id,
                        "function": capability_id,
                        "args": params,
                    },
                    index,
                )
            grounded.append(ground_step(raw, discovery, catalogs))
    return grounded


def draft_steps(
    intent: str, discovery: Discovery | None = None
) -> list[PlanStep]:
    """Map an intent onto grounded meta-tool steps, read-only by default."""
    return _delta_steps_for_intent(intent, discovery)


def catalog_pins(grounded: list[GroundedStep]) -> tuple[str | None, str | None]:
    """Return catalog coordinate/version pins when all capability steps agree."""
    coords = {item.catalog_coordinate for item in grounded if item.catalog_coordinate}
    versions = {item.catalog_version for item in grounded if item.catalog_version}
    if len(coords) == 1 and len(versions) == 1:
        coordinate = next(iter(coords))
        version = next(iter(versions))
        if "@" in version:
            return coordinate, version.rsplit("@", 1)[1]
    return None, None


def create_plan(
    intent: str,
    sage: SageClient,
    predictors: list[Predictor] | None = None,
    predictor_client: PredictorClient | None = None,
    confirmation_token: str | None = None,
    devices: list[dict[str, object]] | None = None,
    discovery: Discovery | None = None,
    work_request: dict[str, Any] | None = None,
    correlation: dict[str, str] | None = None,
    tenant_id: str = "default",
    allocation: dict[str, Any] | None = None,
) -> Plan:
    """Draft a grounded Plan, evaluate with Sage, and pin the verdict."""
    active_discovery = discovery or discovery_from_device_list(devices)
    grounded: list[GroundedStep] = []
    if work_request:
        structured = draft_grounded_for_work_request(
            work_request, active_discovery, allocation
        )
        grounded.extend(structured)
    if not grounded and predictor_client is not None:
        try:
            model_steps = predictor_client.draft_steps(
                intent, devices=devices, discovery=active_discovery
            )
        except Exception:  # noqa: BLE001 - model path must not block planning
            model_steps = None
        if model_steps:
            try:
                grounded.extend(ground_steps(model_steps, active_discovery))
            except GroundingError:
                grounded = []
    if not grounded:
        steps = draft_steps(intent, discovery=active_discovery)
        grounded = ground_steps(steps, active_discovery)
    if len(grounded) > 3:
        grounded = grounded[:3]
    steps = [item.to_plan_step() for item in grounded]
    coordinate, version = catalog_pins(grounded)
    plan_id = f"plan-{uuid4().hex[:12]}"
    provisional = build_plan(
        intent,
        steps,
        _pending_evaluation(),
        plan_id=plan_id,
        capability_catalog=coordinate,
        catalog_version=version,
    )
    sage_context: dict[str, object] = {
        "correlation": correlation or {},
        "tenant_id": tenant_id,
        "plan_id": plan_id,
        "device_context": active_discovery.contexts(),
        "catalog_version": f"{coordinate}@{version}" if coordinate and version else "",
    }
    evaluation = call_sage_evaluate(
        sage,
        provisional,
        confirmed=bool(confirmation_token),
        context=sage_context,
    )
    predictor = (predictors or [])[0] if predictors else None
    return build_plan(
        intent,
        steps,
        evaluation,
        predictor_id=predictor.predictor_id if predictor else None,
        plan_id=plan_id,
        capability_catalog=coordinate,
        catalog_version=version,
    )


def _pending_evaluation() -> SageEvaluation:
    return SageEvaluation(decision_id="pending", version=0, result="deny", trace_ref="")


def capability_catalog_version_for(capability_id: str) -> str:
    """Return the exact ``coordinate@version`` for one capability id."""
    try:
        return combined_catalog_version(find_capability(capability_id))
    except ValueError:
        return ""
