# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Focused unit tests for the capability catalog and canonical hasher."""

import hashlib
import math

import pytest

from nereidpilot.capabilities import (
    CANONICAL_GOAL_STATES,
    CapabilityNotCallableError,
    InvalidParameterError,
    UnknownParameterError,
    canonical_hash,
    canonical_json,
    load_standard_catalogs,
    normalize_angle,
    prepare_call,
)

# Independently specified known-good vector: the digest below was produced
# with ``printf %s '<canonical>' | sha256sum`` (shell), not by the
# canonical_hash function under test.
KNOWN_BATTERY_CANONICAL = (
    '{"capability":"status.battery","device_id":"dev-neutral-01","params":{}}'
)
KNOWN_BATTERY_SHA256 = "90ac35eb13244bb25f260cfbd030a7aff4e7c6d73100a2f9515382c38ab08e6b"


def test_known_literal_hash_matches_independent_digest() -> None:
    assert (
        hashlib.sha256(KNOWN_BATTERY_CANONICAL.encode("utf-8")).hexdigest()
        == KNOWN_BATTERY_SHA256
    )
    assert canonical_hash("status.battery", "dev-neutral-01", {}) == KNOWN_BATTERY_SHA256


def test_canonical_json_sorts_keys_and_uses_compact_separators() -> None:
    assert canonical_json({"b": 1, "a": "x", "c": [1, 2]}) == '{"a":"x","b":1,"c":[1,2]}'


def test_canonical_json_number_forms_are_stable() -> None:
    assert canonical_json({"int": 1, "whole_double": 2.0, "zero": 0.0, "half": 0.5}) == (
        '{"half":0.5,"int":1,"whole_double":2,"zero":0}'
    )


def test_canonical_json_rejects_non_finite_numbers() -> None:
    with pytest.raises(ValueError, match="finite"):
        canonical_json(float("nan"))
    with pytest.raises(ValueError, match="finite"):
        canonical_json(float("inf"))


def test_canonical_json_rejects_non_string_mapping_keys() -> None:
    with pytest.raises(TypeError):
        canonical_json({1: "x"})


def test_normalize_angle_wraps_into_open_left_closed_right_interval() -> None:
    assert normalize_angle(0) == 0.0
    assert normalize_angle(math.pi) == math.pi
    # The left boundary -pi maps to +pi.
    assert normalize_angle(-math.pi) == math.pi
    assert normalize_angle(3 * math.pi) == pytest.approx(math.pi)
    assert normalize_angle(-3 * math.pi) == pytest.approx(math.pi)
    assert normalize_angle(2 * math.pi) == pytest.approx(0.0, abs=1e-12)
    assert normalize_angle(4 * math.pi) == pytest.approx(0.0, abs=1e-12)


def test_normalize_angle_rejects_non_finite() -> None:
    with pytest.raises(InvalidParameterError):
        normalize_angle(float("nan"))


def test_standard_catalogs_load_with_versions_and_expected_ids() -> None:
    catalogs = load_standard_catalogs()
    robot = catalogs["robot-capabilities/v1"]
    media = catalogs["media-capabilities/v1"]
    assert robot.version == "1.0.0"
    assert media.version == "1.0.0"
    assert {
        "status.battery",
        "status.pose",
        "navigation.status",
        "locomotion.velocity",
        "locomotion.stop",
        "posture.set",
        "navigation.goal",
        "navigation.cancel",
        "emergency_stop",
    } <= set(robot.capabilities)
    assert {
        "media.capture_still",
        "media.record_clip",
        "artifact.collect_logs",
    } == set(media.capabilities)
    assert CANONICAL_GOAL_STATES == (
        "idle",
        "accepted",
        "executing",
        "succeeded",
        "failed",
        "canceled",
    )


def test_emergency_stop_is_present_but_not_callable() -> None:
    catalogs = load_standard_catalogs()
    emergency = catalogs["robot-capabilities/v1"].capabilities["emergency_stop"]
    assert emergency.callable is False
    assert emergency.forbidden_in_steps is True
    with pytest.raises(CapabilityNotCallableError):
        prepare_call("emergency_stop", "dev-neutral-01", {}, catalogs)


def test_prepare_goal_applies_defaults_and_normalizes_angle() -> None:
    prepared = prepare_call(
        "navigation.goal",
        "dev-neutral-01",
        {"x_m": 1, "y_m": 2, "theta_rad": 3 * math.pi},
    )
    assert prepared.params["frame"] == "map"
    assert prepared.params["theta_rad"] == pytest.approx(math.pi)
    assert prepared.canonical == (
        '{"capability":"navigation.goal","device_id":"dev-neutral-01",'
        '"params":{"frame":"map","theta_rad":3.141592653589793,"x_m":1,"y_m":2}}'
    )


def test_prepare_velocity_fills_default_vy_and_keeps_wz_radps() -> None:
    prepared = prepare_call(
        "locomotion.velocity",
        "dev-neutral-01",
        {"vx_mps": 0.5, "wz_radps": 0.25},
    )
    assert prepared.params == {"vx_mps": 0.5, "wz_radps": 0.25, "vy_mps": 0}


def test_prepare_rejects_unknown_parameter() -> None:
    with pytest.raises(UnknownParameterError, match="torque_nm"):
        prepare_call(
            "locomotion.velocity",
            "dev-neutral-01",
            {"vx_mps": 0.5, "wz_radps": 0.2, "torque_nm": 1.0},
        )


def test_prepare_rejects_missing_required_parameter() -> None:
    with pytest.raises(InvalidParameterError, match="wz_radps"):
        prepare_call("locomotion.velocity", "dev-neutral-01", {"vx_mps": 0.5})


def test_prepare_rejects_out_of_range_parameter() -> None:
    with pytest.raises(InvalidParameterError, match="maximum"):
        prepare_call(
            "locomotion.velocity",
            "dev-neutral-01",
            {"vx_mps": 5.0, "wz_radps": 0.2},
        )


def test_prepare_rejects_unknown_capability_and_empty_device() -> None:
    from nereidpilot.capabilities import UnknownCapabilityError

    with pytest.raises(UnknownCapabilityError):
        prepare_call("not.a.capability", "dev-neutral-01", {})
    with pytest.raises(InvalidParameterError):
        prepare_call("status.battery", "", {})
