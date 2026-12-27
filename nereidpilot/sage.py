# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""NereidSage gate: every Plan/Mission is evaluated before dispatch.

The production client talks to NereidSage over HTTP and carries the full
correlation/capability/hash/risk/catalog/device context required by the
shared audit and policy contract. ``FakeSageClient`` is the deterministic
stand-in used in tests. Both return the same verdict shape pinned to a
decision version, and a missing/invalid verdict fails closed.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol

import httpx

from .capabilities import (
    combined_catalog_version,
    find_capability,
    load_standard_catalogs,
    prepare_call,
)

if TYPE_CHECKING:
    from .plan import Plan

Result = Literal["allow", "deny", "confirm_required"]

_CORRELATION_KEYS = (
    "session_id",
    "run_id",
    "work_request_id",
    "work_set_id",
    "job_id",
    "mission_id",
    "plan_id",
)


@dataclass(frozen=True)
class SageEvaluation:
    """Sage verdict for one Plan/Mission, pinned to a decision version."""

    decision_id: str
    version: int
    result: Result
    trace_ref: str

    def as_dict(self) -> dict[str, object]:
        """Render as the ``sage_evaluation`` object of the Plan envelope."""
        return {
            "decision_id": self.decision_id,
            "version": self.version,
            "result": self.result,
            "trace_ref": self.trace_ref,
        }


class SageClient(Protocol):
    """Evaluates Plans/Missions before dispatch; never dispatches itself."""

    def evaluate(
        self,
        plan: Plan,
        confirmed: bool = False,
        context: dict[str, object] | None = None,
    ) -> SageEvaluation: ...

    def evaluate_mission(
        self,
        mission: dict[str, Any],
        context: dict[str, object] | None = None,
    ) -> SageEvaluation: ...


def call_sage_evaluate(
    client: SageClient,
    plan: Plan,
    confirmed: bool = False,
    context: dict[str, object] | None = None,
) -> SageEvaluation:
    """Call evaluate with context while tolerating older two-arg test fakes."""
    method = client.evaluate
    try:
        params = inspect.signature(method).parameters
        accepts_context = "context" in params or any(
            param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values()
        )
    except (TypeError, ValueError):
        accepts_context = False
    if accepts_context:
        return method(plan, confirmed=confirmed, context=context)
    return method(plan, confirmed=confirmed)


def call_sage_evaluate_mission(
    client: SageClient,
    mission: dict[str, Any],
    context: dict[str, object] | None = None,
) -> SageEvaluation:
    """Call evaluate_mission while tolerating older test fakes."""
    method = getattr(client, "evaluate_mission", None)
    if not callable(method):
        return client.evaluate(mission_to_plan_shim(mission), confirmed=False)
    result = method(mission, context=context)
    if not isinstance(result, SageEvaluation):
        raise TypeError("evaluate_mission must return SageEvaluation")
    return result


def _normalized_correlation(
    correlation: object,
    *,
    override_plan_id: str = "",
) -> dict[str, str]:
    source: dict[Any, Any] = correlation if isinstance(correlation, dict) else {}
    normalized: dict[str, str] = {}
    for key in _CORRELATION_KEYS:
        raw = source.get(key, "")
        normalized[key] = str(raw) if raw is not None else ""
    if override_plan_id and not normalized.get("plan_id"):
        normalized["plan_id"] = override_plan_id
    if "correlation_id" in source:
        normalized["correlation_id"] = str(source.get("correlation_id") or "")
    return normalized


def _capability_step_context(
    tool: str,
    args: dict[str, Any],
    raw_device_context: dict[str, Any],
) -> dict[str, object]:
    """Derive capability/hash/risk/catalog/device fields for Sage input."""
    if tool not in {"query_device", "invoke_device"}:
        return {}
    device_id = str(args.get("device_id") or "")
    capability_id = str(
        args.get("capability") if tool == "query_device" else args.get("function") or ""
    )
    raw_params = args.get("args", {})
    params = dict(raw_params) if isinstance(raw_params, dict) else {}
    normalized = params
    digest = ""
    risk = "read" if tool == "query_device" else "write"
    catalog_version = ""
    try:
        catalog = load_standard_catalogs()
        capability = find_capability(capability_id, catalog)
        prepared = prepare_call(capability_id, device_id, params, catalog)
        normalized = prepared.params
        digest = prepared.canonical_hash
        risk = capability.risk_class
        catalog_version = combined_catalog_version(capability)
    except Exception:  # noqa: BLE001 - invalid steps stay unhashed and fail at grounding
        normalized = params
    device_context = raw_device_context.get(device_id)
    context: dict[str, object] = {
        "device_id": device_id,
        "capability": capability_id,
        "params": normalized,
        "canonical_hash": digest,
        "risk": risk,
        "catalog_version": catalog_version,
    }
    if isinstance(device_context, dict):
        context["device_profile"] = device_context
        context["device_capabilities"] = list(device_context.get("capabilities", []))
    return context


def build_plan_sage_input(
    plan: Plan,
    confirmed: bool = False,
    context: dict[str, object] | None = None,
) -> dict[str, object]:
    """Construct the Sage ``evaluate`` input for one Plan.

    The full correlation id set, capability/hash/risk, exact catalog
    version, device profile/capabilities and policy context are included at
    top level and per step; tokens/headers/secrets are never included.
    """
    base = context or {}
    plan_dump = plan.model_dump(exclude_none=True)
    correlation = _normalized_correlation(
        base.get("correlation"), override_plan_id=plan.plan_id
    )
    raw_device_context = base.get("device_context")
    device_context = raw_device_context if isinstance(raw_device_context, dict) else {}
    tenant_id = str(base.get("tenant_id") or "")
    mission_version = str(base.get("mission_version") or "")
    enriched_steps: list[dict[str, object]] = []
    first_catalog_version = ""
    for step in plan_dump.get("steps", []):
        if not isinstance(step, dict):
            continue
        enriched = dict(step)
        tool = str(step.get("tool") or "")
        args = step.get("args")
        arg_map = args if isinstance(args, dict) else {}
        meta = _capability_step_context(tool, arg_map, device_context)
        enriched.update(meta)
        if not first_catalog_version and meta.get("catalog_version"):
            first_catalog_version = str(meta["catalog_version"])
        enriched_steps.append(enriched)
    plan_coordinate = str(base.get("catalog_version") or "")
    if not plan_coordinate:
        coordinate = plan.capability_catalog or ""
        version = plan.catalog_version or ""
        if coordinate and version:
            plan_coordinate = f"{coordinate}@{version}"
        elif first_catalog_version:
            plan_coordinate = first_catalog_version
    input_payload: dict[str, object] = {
        **plan_dump,
        "steps": enriched_steps,
        "confirmed": bool(confirmed),
        "tenant_id": tenant_id,
        "correlation": correlation,
        **{key: correlation[key] for key in _CORRELATION_KEYS},
        "catalog_version": plan_coordinate,
        "mission_version": mission_version,
        "policy_context": {
            "confirmed": bool(confirmed),
            "tenant_id": tenant_id,
            "constraints": plan_dump.get("constraints", {}),
            "deadline": (plan_dump.get("constraints") or {}).get("deadline", ""),
        },
        "device_context": device_context,
    }
    return input_payload


def build_mission_sage_input(
    mission: dict[str, Any],
    context: dict[str, object] | None = None,
) -> dict[str, object]:
    """Construct the Sage input for Mission/WorkSet authorization."""
    base = context or {}
    raw_corr = mission.get("correlation")
    correlation = _normalized_correlation(
        raw_corr if isinstance(raw_corr, dict) else base.get("correlation"),
        override_plan_id="",
    )
    if mission.get("mission_id") and not correlation.get("mission_id"):
        correlation["mission_id"] = str(mission["mission_id"])
    if base.get("run_id") and not correlation.get("run_id"):
        correlation["run_id"] = str(base["run_id"])
    raw_device_context = base.get("device_context")
    device_context = raw_device_context if isinstance(raw_device_context, dict) else {}
    mission_version = str(mission.get("mission_schema_version") or "mission/v1")
    enriched_steps: list[dict[str, object]] = []
    first_catalog_version = ""
    for step in mission.get("steps", []):
        if not isinstance(step, dict):
            continue
        enriched = dict(step)
        capability_id = str(step.get("capability") or "")
        params = step.get("params")
        param_map = params if isinstance(params, dict) else {}
        device_id = str(mission.get("device_id") or "")
        normalized = param_map
        digest = ""
        risk = str(step.get("risk") or "write")
        catalog_version = ""
        try:
            catalog = load_standard_catalogs()
            capability = find_capability(capability_id, catalog)
            prepared = prepare_call(capability_id, device_id, param_map, catalog)
            normalized = prepared.params
            digest = prepared.canonical_hash
            risk = capability.risk_class
            catalog_version = combined_catalog_version(capability)
        except Exception:  # noqa: BLE001 - schema validation already covers shape
            normalized = param_map
        enriched.update(
            {
                "device_id": device_id,
                "capability": capability_id,
                "params": normalized,
                "canonical_hash": digest,
                "risk": risk,
                "catalog_version": catalog_version,
            }
        )
        if not first_catalog_version and catalog_version:
            first_catalog_version = catalog_version
        enriched_steps.append(enriched)
    device_id = str(mission.get("device_id") or "")
    device_profile = device_context.get(device_id)
    input_payload: dict[str, object] = {
        "mission": mission,
        "steps": enriched_steps,
        "tenant_id": str(mission.get("tenant_id") or base.get("tenant_id") or ""),
        "device_id": device_id,
        "correlation": correlation,
        **{key: correlation[key] for key in _CORRELATION_KEYS},
        "catalog_version": str(base.get("catalog_version") or first_catalog_version),
        "mission_version": mission_version or "mission/v1",
        "policy_context": {
            "tenant_id": str(mission.get("tenant_id") or base.get("tenant_id") or ""),
            "deadline": mission.get("deadline", ""),
            "budget": mission.get("budget", {}),
            "policy": mission.get("policy", {}),
            "authorization": mission.get("authorization", {}),
        },
        "device_profile": device_profile if isinstance(device_profile, dict) else {},
        "device_capabilities": (
            list(device_profile.get("capabilities", []))
            if isinstance(device_profile, dict)
            else []
        ),
    }
    return input_payload


class HttpSageClient:
    """HTTP Sage client: POST ``/api/v1/sage/decisions/{id}/evaluate``.

    The decision (id + version) is pre-provisioned by NereidSage; the
    verdict lives in ``output`` and must carry ``result`` in
    ``allow | deny | confirm_required``. A verdict without ``result``
    fails closed (raises) — never treated as allow. ``client`` is
    injectable for tests (httpx MockTransport).
    """

    def __init__(
        self,
        base_url: str,
        decision_id: str,
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._decision_id = decision_id
        self._client = client or httpx.Client(timeout=30.0)

    def evaluate(
        self,
        plan: Plan,
        confirmed: bool = False,
        context: dict[str, object] | None = None,
    ) -> SageEvaluation:
        payload = build_plan_sage_input(plan, confirmed=confirmed, context=context)
        return self._post(payload)

    def evaluate_mission(
        self,
        mission: dict[str, Any],
        context: dict[str, object] | None = None,
    ) -> SageEvaluation:
        payload = build_mission_sage_input(mission, context=context)
        return self._post(payload)

    def _post(self, sage_input: dict[str, object]) -> SageEvaluation:
        response = self._client.post(
            f"{self._base_url}/api/v1/sage/decisions/{self._decision_id}/evaluate",
            json={
                "input": sage_input,
                "dry_run": False,
                "trace": True,
            },
        )
        response.raise_for_status()
        data = response.json()
        output = data.get("output") or {}
        if not isinstance(output, dict) or output.get("result") not in (
            "allow",
            "deny",
            "confirm_required",
        ):
            raise ValueError(f"sage decision {self._decision_id} returned no verdict")
        return SageEvaluation(
            decision_id=str(data.get("id", self._decision_id)),
            version=int(data.get("version", 0)),
            result=output["result"],
            trace_ref=str(output.get("trace_ref", "")),
        )


class FakeSageClient:
    """Deterministic Sage stand-in for v0.0.1 and tests.

    Read-only Plans are allowed; write Plans require confirmation;
    Plans exceeding the edge bound (``max_steps > 3``) are denied.
    """

    def __init__(self, version: int = 1) -> None:
        self.version = version
        self._counter = 0

    def evaluate(
        self,
        plan: Plan,
        confirmed: bool = False,
        context: dict[str, object] | None = None,
    ) -> SageEvaluation:
        del context
        self._counter += 1
        if plan.constraints.max_steps > 3:
            result: Result = "deny"
        elif any(not step.read_only for step in plan.steps) and not confirmed:
            result = "confirm_required"
        else:
            result = "allow"
        return SageEvaluation(
            decision_id=f"sage-dec-{self._counter}",
            version=self.version,
            result=result,
            trace_ref=f"trace/{plan.plan_id}",
        )

    def evaluate_mission(
        self,
        mission: dict[str, Any],
        context: dict[str, object] | None = None,
    ) -> SageEvaluation:
        del context
        self._counter += 1
        raw_steps = mission.get("steps")
        steps: list[Any] = raw_steps if isinstance(raw_steps, list) else []
        raw_budget = mission.get("budget")
        budget: dict[str, Any] = raw_budget if isinstance(raw_budget, dict) else {}
        max_calls = int(budget.get("max_capability_calls", 0) or 0)
        denied = any(
            isinstance(step, dict)
            and (
                step.get("capability") == "emergency_stop"
                or step.get("risk") == "safety"
            )
            for step in steps
        )
        if denied:
            result: Result = "deny"
        elif max_calls and len(steps) > max_calls:
            result = "deny"
        else:
            result = "allow"
        mission_id = str(mission.get("mission_id") or "")
        return SageEvaluation(
            decision_id=f"sage-dec-{self._counter}",
            version=self.version,
            result=result,
            trace_ref=f"trace/{mission_id}",
        )


def mission_to_plan_shim(mission: dict[str, Any]) -> Plan:
    """Minimal Plan-shaped shim for legacy test fakes lacking mission eval."""
    from .plan import Constraints, Plan, PlanStep

    steps: list[PlanStep] = []
    for index, raw in enumerate(mission.get("steps", []), start=1):
        if not isinstance(raw, dict):
            continue
        capability_id = str(raw.get("capability") or "")
        risk = str(raw.get("risk") or "write")
        read_only = risk == "read"
        steps.append(
            PlanStep(
                step_id=str(raw.get("step_id") or f"step-{index}"),
                tool="query_device" if read_only else "invoke_device",
                args={"capability": capability_id, "args": raw.get("params", {})},
                read_only=read_only,
                confirmation_required=not read_only,
            )
        )
    return Plan(
        plan_id=str(mission.get("mission_id") or "mission"),
        sage_evaluation={"decision_id": "pending", "version": 0, "result": "deny", "trace_ref": ""},
        steps=steps or [PlanStep(step_id="s1", tool="describe_fleet", read_only=True, confirmation_required=False)],
        constraints=Constraints(max_steps=3, deadline="2099-01-01T00:00:00Z"),
    )
