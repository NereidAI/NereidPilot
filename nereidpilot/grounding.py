# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Device/capability grounding for Plans, tool calls and Sage context.

Every device-scoped step is validated against freshly discovered devices
(Fleet preferred, Link fallback) and the versioned capability catalogs.
No device id or non-catalog function is ever fabricated: ungrounded
device operations fail closed. The resulting ``GroundedStep`` carries the
canonical hash, risk class and exact catalog version used by audit and
Sage records.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .capabilities import (
    CapabilityCatalog,
    CapabilityNotCallableError,
    UnknownCapabilityError,
    combined_catalog_version,
    find_capability,
    load_standard_catalogs,
    prepare_call,
)
from .catalogue import load_catalogue
from .plan import PlanStep


class GroundingError(ValueError):
    """A step has no valid basis in discovered devices/capabilities."""


@dataclass(frozen=True)
class DeviceObservation:
    """One discovered device and its authoritative capability set."""

    device_id: str
    name: str = ""
    device_type: str = ""
    link_device_id: str = ""
    capabilities: tuple[str, ...] = ()
    online: bool = True
    enabled: bool = True
    zone: str = ""
    snapshot: dict[str, object] = field(default_factory=dict)

    def context(self) -> dict[str, object]:
        """Return device profile/capabilities for Sage and audit context."""
        return {
            "device_id": self.device_id,
            "name": self.name,
            "device_type": self.device_type,
            "link_device_id": self.link_device_id,
            "capabilities": list(self.capabilities),
            "online": self.online,
            "enabled": self.enabled,
            "zone": self.zone,
            "snapshot": dict(self.snapshot),
        }


@dataclass(frozen=True)
class Discovery:
    """Fresh device snapshot set used for grounding one run or plan."""

    devices: dict[str, DeviceObservation] = field(default_factory=dict)
    source: str = "none"

    def supports(self, device_id: str, capability: str) -> bool:
        """Return whether a discovered device advertises a capability."""
        device = self.devices.get(device_id)
        return device is not None and capability in device.capabilities

    def device_context(self, device_id: str) -> dict[str, object]:
        """Return one device context, or an empty dict for unknown ids."""
        device = self.devices.get(device_id)
        return device.context() if device else {}

    def contexts(self) -> dict[str, dict[str, object]]:
        """Return the full device-context map for Sage inputs."""
        return {device_id: item.context() for device_id, item in self.devices.items()}

    def supporting(self, capability: str) -> list[DeviceObservation]:
        """List discovered devices advertising one capability."""
        return [
            device for device in self.devices.values() if capability in device.capabilities
        ]


@dataclass(frozen=True)
class GroundedStep:
    """A step validated against discovery and the capability catalog."""

    step_id: str
    tool: str
    args: dict[str, object]
    capability: str
    device_id: str
    canonical_hash: str
    risk: str
    read_only: bool
    confirmation_required: bool
    catalog_version: str = ""
    catalog_coordinate: str = ""

    def to_plan_step(self) -> PlanStep:
        """Convert to the wire ``PlanStep`` model."""
        return PlanStep(
            step_id=self.step_id,
            tool=self.tool,
            args=dict(self.args),
            read_only=self.read_only,
            confirmation_required=self.confirmation_required,
        )


def discovery_from_records(
    records: list[dict[str, object]], source: str = "discovery"
) -> Discovery:
    """Convert raw Fleet/Link device JSON records into a Discovery."""
    devices: dict[str, DeviceObservation] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        device_id = str(record.get("id") or record.get("device_id") or "")
        if not device_id:
            continue
        capabilities: list[str] = []
        raw_caps = record.get("capabilities")
        if isinstance(raw_caps, list):
            for item in raw_caps:
                if isinstance(item, str):
                    capabilities.append(item)
                elif isinstance(item, dict) and item.get("id"):
                    capabilities.append(str(item["id"]))
        snapshots = record.get("snapshots")
        snapshot: dict[str, object] = {}
        if isinstance(snapshots, list) and snapshots:
            last = snapshots[-1]
            if isinstance(last, dict):
                snapshot = dict(last)
        elif isinstance(record.get("snapshot"), dict):
            raw_snapshot = record["snapshot"]
            snapshot = dict(raw_snapshot) if isinstance(raw_snapshot, dict) else {}
        devices[device_id] = DeviceObservation(
            device_id=device_id,
            name=str(record.get("name") or record.get("canonical_name") or ""),
            device_type=str(record.get("class") or record.get("device_type") or ""),
            link_device_id=str(record.get("link_device_id") or ""),
            capabilities=tuple(dict.fromkeys(capabilities)),
            online=bool(record.get("online", True)),
            enabled=bool(record.get("enabled", True)),
            zone=str(record.get("zone") or ""),
            snapshot=snapshot,
        )
    return Discovery(devices=devices, source=source if devices else "none")


def discovery_from_device_list(devices: list[dict[str, object]] | None) -> Discovery:
    """Build a Discovery from the legacy ``devices`` list shape."""
    if not devices:
        return Discovery()
    return discovery_from_records(list(devices), source="devices")


class GroundingService:
    """Discover devices/capabilities from Fleet first, then Link."""

    def __init__(self, fleet: object | None = None, link: object | None = None) -> None:
        self.fleet = fleet
        self.link = link

    def discover(
        self, tenant_id: str = "", constraints: dict[str, object] | None = None
    ) -> Discovery:
        """Fetch fresh devices and snapshots; never fabricate missing data."""
        del tenant_id, constraints
        if self.fleet is not None:
            list_devices = getattr(self.fleet, "list_devices", None)
            if callable(list_devices):
                try:
                    records = list_devices()
                except Exception:  # noqa: BLE001 - grounding degrades to next source
                    records = []
                if isinstance(records, list) and records:
                    enriched: list[dict[str, object]] = []
                    for record in records:
                        if not isinstance(record, dict):
                            continue
                        item = dict(record)
                        device_id = str(item.get("id") or "")
                        list_snapshots = getattr(self.fleet, "list_device_snapshots", None)
                        if device_id and callable(list_snapshots):
                            try:
                                snapshots = list_snapshots(device_id)
                            except Exception:  # noqa: BLE001 - snapshot best effort
                                snapshots = []
                            if isinstance(snapshots, list) and snapshots:
                                item["snapshots"] = snapshots
                        enriched.append(item)
                    discovery = discovery_from_records(enriched, source="fleet")
                    if discovery.devices:
                        return discovery
        if self.link is not None:
            fetch_devices = getattr(self.link, "fetch_devices", None)
            if callable(fetch_devices):
                try:
                    records = fetch_devices()
                except Exception:  # noqa: BLE001 - grounding degrades to empty
                    records = []
                if isinstance(records, list) and records:
                    discovery = discovery_from_records(
                        [item for item in records if isinstance(item, dict)],
                        source="link",
                    )
                    if discovery.devices:
                        return discovery
            fetch_ids = getattr(self.link, "fetch_device_ids", None)
            if callable(fetch_ids):
                try:
                    legacy = fetch_ids()
                except Exception:  # noqa: BLE001 - grounding degrades to empty
                    legacy = []
                if isinstance(legacy, list) and legacy:
                    discovery = discovery_from_records(
                        [item for item in legacy if isinstance(item, dict)],
                        source="link",
                    )
                    if discovery.devices:
                        return discovery
        return Discovery()


def _device_must_support(device_id: str, capability: str, discovery: Discovery) -> None:
    if device_id not in discovery.devices:
        raise GroundingError(
            f"device {device_id!r} is not in the discovered Fleet/Link device set"
        )
    if capability not in discovery.devices[device_id].capabilities:
        raise GroundingError(
            f"device {device_id!r} does not advertise capability {capability!r}"
        )


def ground_step(
    step: PlanStep,
    discovery: Discovery | None = None,
    catalogs: dict[str, CapabilityCatalog] | None = None,
    *,
    require_discovery: bool = True,
) -> GroundedStep:
    """Validate one step and derive flags/hash/risk from the registry."""
    catalogue = load_catalogue()
    tool = catalogue.get(step.tool)
    if tool is None:
        raise GroundingError(f"unknown meta-tool {step.tool!r}")
    if step.read_only != tool.read_only:
        raise GroundingError(
            f"step {step.step_id}: read_only disagrees with catalogue for {step.tool}"
        )
    if step.read_only and step.confirmation_required:
        raise GroundingError(
            f"step {step.step_id}: read-only tool must not require confirmation"
        )
    loaded_catalogs = catalogs or load_standard_catalogs()
    if step.tool not in {"query_device", "invoke_device", "get_device_functions"}:
        return GroundedStep(
            step_id=step.step_id,
            tool=step.tool,
            args=dict(step.args),
            capability="",
            device_id="",
            canonical_hash="",
            risk="read",
            read_only=step.read_only,
            confirmation_required=step.confirmation_required,
        )

    device_id = str(step.args.get("device_id") or "")
    if not device_id:
        raise GroundingError(f"step {step.step_id}: device_id is required")
    if require_discovery:
        if discovery is None or not discovery.devices:
            raise GroundingError(
                f"step {step.step_id}: no discovered devices available for {device_id!r}"
            )
        if device_id not in discovery.devices:
            raise GroundingError(
                f"step {step.step_id}: device {device_id!r} is not discovered"
            )
    if step.tool == "get_device_functions":
        return GroundedStep(
            step_id=step.step_id,
            tool=step.tool,
            args=dict(step.args),
            capability="",
            device_id=device_id,
            canonical_hash="",
            risk="read",
            read_only=True,
            confirmation_required=False,
        )

    if step.tool == "query_device":
        capability_id = str(step.args.get("capability") or "")
    else:
        capability_id = str(step.args.get("function") or "")
    if not capability_id:
        raise GroundingError(f"step {step.step_id}: capability/function is required")
    try:
        capability = find_capability(capability_id, loaded_catalogs)
    except UnknownCapabilityError as exc:
        raise GroundingError(f"step {step.step_id}: {exc}") from exc
    if not capability.callable or capability.forbidden_in_steps:
        raise GroundingError(
            f"step {step.step_id}: capability {capability_id!r} is not callable in steps"
        )
    if capability.risk_class == "safety" or capability.risk_class == "read":
        if step.tool == "invoke_device" and capability.risk_class == "read":
            raise GroundingError(
                f"step {step.step_id}: read capability {capability_id!r} must use query_device"
            )
        if capability.risk_class == "safety":
            raise GroundingError(
                f"step {step.step_id}: safety capability {capability_id!r} is forbidden"
            )
    if step.tool == "query_device":
        if capability.tool != "query_device" or capability.risk_class != "read":
            raise GroundingError(
                f"step {step.step_id}: capability {capability_id!r} is not a read capability"
            )
        if step.confirmation_required:
            raise GroundingError(
                f"step {step.step_id}: query_device must not require confirmation"
            )
    else:
        if capability.tool != "invoke_device" or capability.risk_class == "read":
            raise GroundingError(
                f"step {step.step_id}: capability {capability_id!r} must use query_device"
            )
        if not step.confirmation_required:
            raise GroundingError(
                f"step {step.step_id}: write capability requires confirmation policy"
            )

    raw_params = step.args.get("args", {})
    if not isinstance(raw_params, dict):
        raise GroundingError(f"step {step.step_id}: args must be an object")
    if require_discovery and discovery is not None:
        _device_must_support(device_id, capability_id, discovery)
    try:
        prepared = prepare_call(capability_id, device_id, raw_params, loaded_catalogs)
    except (UnknownCapabilityError, CapabilityNotCallableError, ValueError) as exc:
        raise GroundingError(f"step {step.step_id}: {exc}") from exc
    normalized_args = dict(step.args)
    normalized_args["args"] = prepared.params
    if step.tool == "query_device":
        normalized_args["capability"] = capability_id
    else:
        normalized_args["function"] = capability_id
    if step.tool == "invoke_device" and "confirm_token" in step.args:
        normalized_args["confirm_token"] = step.args["confirm_token"]
    return GroundedStep(
        step_id=step.step_id,
        tool=step.tool,
        args=normalized_args,
        capability=capability_id,
        device_id=device_id,
        canonical_hash=prepared.canonical_hash,
        risk=capability.risk_class,
        read_only=step.tool == "query_device",
        confirmation_required=step.tool == "invoke_device",
        catalog_version=combined_catalog_version(capability),
        catalog_coordinate=capability.catalog_coordinate,
    )


def ground_steps(
    steps: list[PlanStep],
    discovery: Discovery | None = None,
    catalogs: dict[str, CapabilityCatalog] | None = None,
    *,
    require_discovery: bool = True,
) -> list[GroundedStep]:
    """Validate an ordered step list, failing closed on the first violation."""
    return [
        ground_step(step, discovery, catalogs, require_discovery=require_discovery)
        for step in steps
    ]


def capability_request_items(work_request: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Extract structured capability request items from a work request.

    Accepts ``desired.capabilities``, ``desired.queries``, ``desired.actions``
    and ``constraints.required_capabilities``. Each item normalizes to
    ``{capability, device_id, args}``; item-level ``device_id`` is only a
    filter verified against discovery, never an invented target.
    """
    if not isinstance(work_request, dict):
        return []
    desired = work_request.get("desired")
    if not isinstance(desired, dict):
        desired = {}
    raw_items: list[Any] = []
    for key in ("capabilities", "queries", "actions"):
        value = desired.get(key)
        if isinstance(value, list):
            raw_items.extend(value)
    constraints = work_request.get("constraints")
    if isinstance(constraints, dict):
        required = constraints.get("required_capabilities")
        if isinstance(required, list):
            raw_items.extend(required)
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for raw in raw_items:
        capability = ""
        device_id = ""
        args: dict[str, Any] = {}
        if isinstance(raw, str):
            capability = raw
        elif isinstance(raw, dict):
            capability = str(raw.get("capability") or raw.get("id") or "")
            device_id = str(raw.get("device_id") or "")
            raw_args = raw.get("args", raw.get("params", {}))
            if isinstance(raw_args, dict):
                args = dict(raw_args)
        if not capability:
            continue
        marker = (capability, device_id, repr(sorted(args.items())))
        if marker in seen:
            continue
        seen.add(marker)
        normalized.append(
            {"capability": capability, "device_id": device_id, "args": args}
        )
    return normalized
