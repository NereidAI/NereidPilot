# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Versioned capability catalogs, parameter normalization and canonical hashes.

This module is the Pilot-side owner of the shared capability contract
formalized in ``contracts/capabilities/`` (agentic-foundation v0.0.1
00-contract.md §4-§5):

* loads the standard capability catalogs (``robot-capabilities/v1`` and
  ``media-capabilities/v1``) and validates their committed shape;
* validates capability call parameters against the catalog, rejecting
  unknown parameters (fail closed);
* applies documented defaults, numeric ranges, enums and angle
  normalization (angles in radians wrapped to ``(-pi, pi]``) before
  hashing;
* computes ``canonical_hash = sha256_hex(canonical_json(
  {"capability", "device_id", "params"}))`` with a constrained,
  deterministic JCS-like canonical JSON encoder for the supported JSON
  data model (object/array/string/number/boolean/null).

The encoder is deliberately small and dependency-free (stdlib only). It
is not a complete RFC 8785 implementation; only the shapes used by
capability calls are supported, and every published vector under
``contracts/capabilities/vectors/`` is specified against this exact
encoding so sibling products can match the hashes.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

CAPABILITIES_DIR = Path(__file__).resolve().parents[1] / "contracts" / "capabilities"

#: Canonical goal/navigation states (00-contract.md §4.4).
CANONICAL_GOAL_STATES: tuple[str, ...] = (
    "idle",
    "accepted",
    "executing",
    "succeeded",
    "failed",
    "canceled",
)


class CapabilityContractError(ValueError):
    """Base class for capability contract violations."""


class CatalogLoadError(CapabilityContractError):
    """A committed catalog document is missing or malformed."""


class UnknownCapabilityError(CapabilityContractError):
    """The capability id is absent from every loaded catalog."""


class UnknownParameterError(CapabilityContractError):
    """The call contains a parameter not declared by the capability."""


class InvalidParameterError(CapabilityContractError):
    """A declared parameter has the wrong type, range or enum value."""


class CapabilityNotCallableError(CapabilityContractError):
    """The capability exists for discovery/audit only (e.g. emergency_stop)."""


@dataclass(frozen=True)
class ParameterSpec:
    """One declared capability parameter."""

    name: str
    type: str
    required: bool
    default: object | None
    minimum: float | None
    maximum: float | None
    unit: str | None
    enum: tuple[object, ...] | None
    normalize_angle: bool


@dataclass(frozen=True)
class Capability:
    """One capability entry from a versioned catalog."""

    identifier: str
    catalog_coordinate: str
    catalog_version: str
    risk_class: str
    tool: str | None
    callable: bool
    forbidden_in_steps: bool
    parameters: dict[str, ParameterSpec]


@dataclass(frozen=True)
class CapabilityCatalog:
    """A loaded capability catalog file."""

    coordinate: str
    version: str
    path: Path
    capabilities: dict[str, Capability]


@dataclass(frozen=True)
class PreparedCall:
    """A normalized capability call and its canonical hash input."""

    capability: str
    device_id: str
    params: dict[str, object]
    canonical: str
    canonical_hash: str


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    raise CatalogLoadError(f"numeric bound must be a number, got {value!r}")


def _parse_parameter(name: str, raw: object) -> ParameterSpec:
    if not isinstance(raw, dict):
        raise CatalogLoadError(f"parameter {name!r} must be an object")
    type_name = raw.get("type")
    if not isinstance(type_name, str):
        raise CatalogLoadError(f"parameter {name!r} requires a string type")
    enum_raw = raw.get("enum")
    enum = tuple(enum_raw) if isinstance(enum_raw, list) else None
    return ParameterSpec(
        name=name,
        type=type_name,
        required=bool(raw.get("required", False)),
        default=raw.get("default"),
        minimum=_optional_float(raw.get("minimum")),
        maximum=_optional_float(raw.get("maximum")),
        unit=raw.get("unit") if isinstance(raw.get("unit"), str) else None,
        enum=enum,
        normalize_angle=bool(raw.get("normalize_angle", False)),
    )


def load_catalog(path: Path) -> CapabilityCatalog:
    """Load and structurally validate one capability catalog JSON file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogLoadError(f"cannot load catalog {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise CatalogLoadError(f"catalog {path} root must be an object")
    coordinate = data.get("coordinate")
    version = data.get("version")
    entries = data.get("capabilities")
    if not isinstance(coordinate, str) or not coordinate:
        raise CatalogLoadError(f"catalog {path} requires a string coordinate")
    if not isinstance(version, str) or not version:
        raise CatalogLoadError(f"catalog {path} requires a string version")
    if not isinstance(entries, list) or not entries:
        raise CatalogLoadError(f"catalog {path} requires a non-empty capabilities array")

    capabilities: dict[str, Capability] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise CatalogLoadError(f"catalog {path} capability entries must be objects")
        identifier = entry.get("id")
        if not isinstance(identifier, str) or not identifier:
            raise CatalogLoadError(f"catalog {path} has a capability without string id")
        if identifier in capabilities:
            raise CatalogLoadError(f"duplicate capability id {identifier!r} in {path}")
        raw_params = entry.get("params", {})
        if not isinstance(raw_params, dict):
            raise CatalogLoadError(f"capability {identifier} params must be an object")
        parameters = {
            name: _parse_parameter(name, spec) for name, spec in raw_params.items()
        }
        risk_class = entry.get("class", "write")
        tool = entry.get("tool")
        forbidden_in_steps = bool(
            entry.get("forbidden_in_steps", False)
            or entry.get("forbidden_in_plan_steps", False)
            or entry.get("forbidden_in_mission_steps", False)
        )
        capabilities[identifier] = Capability(
            identifier=identifier,
            catalog_coordinate=coordinate,
            catalog_version=version,
            risk_class=str(risk_class),
            tool=tool if isinstance(tool, str) else None,
            callable=bool(entry.get("callable", True)),
            forbidden_in_steps=forbidden_in_steps,
            parameters=parameters,
        )
    return CapabilityCatalog(
        coordinate=coordinate, version=version, path=path, capabilities=capabilities
    )


def load_standard_catalogs(directory: Path | None = None) -> dict[str, CapabilityCatalog]:
    """Load every ``*-capabilities-v*.json`` catalog keyed by coordinate."""
    target = directory or CAPABILITIES_DIR
    catalogs: dict[str, CapabilityCatalog] = {}
    for path in sorted(target.glob("*-capabilities-v*.json")):
        catalog = load_catalog(path)
        if catalog.coordinate in catalogs:
            raise CatalogLoadError(f"duplicate catalog coordinate {catalog.coordinate}")
        catalogs[catalog.coordinate] = catalog
    if not catalogs:
        raise CatalogLoadError(f"no capability catalogs found in {target}")
    return catalogs


def find_capability(
    capability_id: str, catalogs: dict[str, CapabilityCatalog] | None = None
) -> Capability:
    """Find one capability across the loaded catalogs or raise."""
    for catalog in (catalogs or load_standard_catalogs()).values():
        capability = catalog.capabilities.get(capability_id)
        if capability is not None:
            return capability
    raise UnknownCapabilityError(f"unknown capability: {capability_id}")


def all_capabilities(
    catalogs: dict[str, CapabilityCatalog] | None = None,
) -> dict[str, Capability]:
    """Return every capability across loaded catalogs keyed by id."""
    loaded = catalogs or load_standard_catalogs()
    return {
        identifier: capability
        for catalog in loaded.values()
        for identifier, capability in catalog.capabilities.items()
    }


def combined_catalog_version(capability: Capability) -> str:
    """Render exact ``coordinate@version`` used in audit/Sage records."""
    return f"{capability.catalog_coordinate}@{capability.catalog_version}"


def capability_summary_text(catalogs: dict[str, CapabilityCatalog] | None = None) -> str:
    """Render the capability registry for predictor system prompts.

    This is the single source of capability metadata shown to the model:
    risk class, tool, units/enums and bounds come from the versioned JSON
    catalog, never from free-text model output.
    """
    lines: list[str] = []
    for identifier, capability in sorted(all_capabilities(catalogs).items()):
        if not capability.callable or capability.forbidden_in_steps:
            continue
        params = ", ".join(
            f"{name}:{spec.type}"
            + ("*" if spec.required else "")
            + (f"[{spec.minimum}..{spec.maximum}]" if spec.minimum is not None else "")
            + (f" unit={spec.unit}" if spec.unit else "")
            + (f" enum={list(spec.enum)}" if spec.enum is not None else "")
            for name, spec in sorted(capability.parameters.items())
        )
        lines.append(
            f"- {identifier} tool={capability.tool} risk={capability.risk_class} "
            f"params={{ {params} }}"
        )
    return "\n".join(lines)


def normalize_angle(theta_rad: float) -> float:
    """Wrap a radian angle into the canonical range ``(-pi, pi]``.

    Uses modulo wrapping followed by the single boundary correction so
    that ``-pi`` maps to ``+pi`` (the interval is open on the left).
    """
    if not isinstance(theta_rad, (int, float)) or isinstance(theta_rad, bool):
        raise InvalidParameterError("angle must be a finite number")
    value = float(theta_rad)
    if not math.isfinite(value):
        raise InvalidParameterError("angle must be finite")
    wrapped = math.fmod(value + math.pi, 2.0 * math.pi)
    if wrapped < 0.0:
        wrapped += 2.0 * math.pi
    wrapped -= math.pi
    if wrapped == -math.pi:
        return math.pi
    return wrapped


def _encode_scalar(value: object) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("canonical JSON supports finite numbers only")
        # JCS-style number form: integral doubles serialize without ".0".
        if value == 0.0:
            return "0"
        if value.is_integer():
            return str(int(value))
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    raise TypeError(f"unsupported canonical JSON scalar: {type(value).__name__}")


def canonical_json(value: object) -> str:
    """Encode the supported JSON data model in deterministic canonical form.

    Object keys are sorted by Unicode code point, separators are compact,
    strings keep non-ASCII characters as UTF-8, and numbers use stable
    shortest-round-trip serialization. Only dict/list/str/int/float/bool/
    None are supported; mappings must have string keys.
    """
    if isinstance(value, dict):
        parts: list[str] = []
        for key in sorted(value):
            if not isinstance(key, str):
                raise TypeError("canonical JSON object keys must be strings")
            parts.append(f"{json.dumps(key, ensure_ascii=False)}:{canonical_json(value[key])}")
        return "{" + ",".join(parts) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonical_json(item) for item in value) + "]"
    return _encode_scalar(value)


def canonical_hash(capability: str, device_id: str, params: dict[str, object]) -> str:
    """Compute the shared ``canonical_hash`` for one capability call."""
    canonical = canonical_json(
        {"capability": capability, "device_id": device_id, "params": params}
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _check_type(spec: ParameterSpec, value: object) -> bool:
    type_name = spec.type
    if type_name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_name == "string":
        return isinstance(value, str)
    if type_name == "boolean":
        return isinstance(value, bool)
    if type_name == "array":
        return isinstance(value, list)
    if type_name == "object":
        return isinstance(value, dict)
    return True


def prepare_params(capability: Capability, params: dict[str, object]) -> dict[str, object]:
    """Validate and normalize call parameters against a capability spec.

    Unknown parameters are rejected; declared defaults are filled for
    absent optional parameters; angle fields are wrapped into
    ``(-pi, pi]``; numeric bounds and enums are enforced.
    """
    declared = capability.parameters
    unknown = sorted(set(params) - set(declared))
    if unknown:
        raise UnknownParameterError(
            f"capability {capability.identifier}: unknown parameter(s): {', '.join(unknown)}"
        )

    prepared: dict[str, object] = {}
    for name, spec in declared.items():
        if name not in params:
            if spec.required:
                raise InvalidParameterError(
                    f"capability {capability.identifier}: missing required parameter {name}"
                )
            if spec.default is not None:
                prepared[name] = spec.default
            continue
        value = params[name]
        if not _check_type(spec, value):
            raise InvalidParameterError(
                f"capability {capability.identifier}.{name}: expected {spec.type}, "
                f"got {type(value).__name__}"
            )
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            number = float(value)
            if not math.isfinite(number):
                raise InvalidParameterError(
                    f"capability {capability.identifier}.{name}: number must be finite"
                )
            if spec.minimum is not None and number < spec.minimum:
                raise InvalidParameterError(
                    f"capability {capability.identifier}.{name}: {number} < minimum {spec.minimum}"
                )
            if spec.maximum is not None and number > spec.maximum:
                raise InvalidParameterError(
                    f"capability {capability.identifier}.{name}: {number} > maximum {spec.maximum}"
                )
            if spec.normalize_angle:
                number = normalize_angle(number)
                value = number
        if spec.enum is not None and value not in spec.enum:
            raise InvalidParameterError(
                f"capability {capability.identifier}.{name}: {value!r} not in {list(spec.enum)}"
            )
        prepared[name] = value
    return prepared


def prepare_call(
    capability_id: str,
    device_id: str,
    params: dict[str, object],
    catalogs: dict[str, CapabilityCatalog] | None = None,
) -> PreparedCall:
    """Validate a capability call and return normalized params + hash.

    Discovery/audit-only capabilities (``emergency_stop``) are never
    callable through this path.
    """
    if not isinstance(device_id, str) or not device_id:
        raise InvalidParameterError("device_id must be a non-empty string")
    if not isinstance(params, dict):
        raise InvalidParameterError("params must be an object")
    capability = find_capability(capability_id, catalogs)
    if not capability.callable or capability.forbidden_in_steps:
        raise CapabilityNotCallableError(
            f"capability {capability_id} is discovery/audit-only and forbidden in Plans/Missions"
        )
    normalized = prepare_params(capability, params)
    canonical = canonical_json(
        {"capability": capability_id, "device_id": device_id, "params": normalized}
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return PreparedCall(
        capability=capability_id,
        device_id=device_id,
        params=normalized,
        canonical=canonical,
        canonical_hash=digest,
    )
