# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Contract inventory conformance tests (agentic-foundation v0.0.1 §4.A).

Every committed JSON document parses; every JSON Schema is a valid
2020-12 schema; every positive/negative vector behaves as declared; the
published canonical hashes, state mapping and two-brand render fixtures
match the Pilot implementation. These vectors are normative for sibling
products and use neutral fixture ids only.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from nereidpilot.capabilities import (
    CANONICAL_GOAL_STATES,
    CapabilityNotCallableError,
    InvalidParameterError,
    UnknownParameterError,
    load_standard_catalogs,
    normalize_angle,
    prepare_call,
)

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"
CAP_DIR = CONTRACTS / "capabilities"
VECTORS = CAP_DIR / "vectors"

EXAMPLE_GROUPS = (
    "mission_examples",
    "delivery_examples",
    "event_examples",
    "artifact_examples",
    "audit_examples",
)

ERROR_BY_KIND = {
    "unknown_parameter": UnknownParameterError,
    "invalid_parameter": InvalidParameterError,
    "not_callable": CapabilityNotCallableError,
}


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def schema_files() -> dict[str, dict[str, Any]]:
    return {
        path.name: _load_json(path)
        for path in CONTRACTS.rglob("*.schema.json")
    }


@pytest.fixture(scope="module")
def registry(schema_files: dict[str, dict[str, Any]]) -> Registry:
    return Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema)) for schema in schema_files.values()
    )


def _validator(
    schema_file: str, schema_files: dict[str, dict[str, Any]], registry: Registry
) -> Draft202012Validator:
    return Draft202012Validator(schema_files[schema_file], registry=registry)


def _error_paths(errors: list[Any]) -> list[tuple[str, ...]]:
    return [tuple(str(part) for part in error.absolute_path) for error in errors]


def _assert_example(
    example: dict[str, Any],
    schema_files: dict[str, dict[str, Any]],
    registry: Registry,
) -> None:
    validator = _validator(example["schema_file"], schema_files, registry)
    errors = list(validator.iter_errors(example["instance"]))
    if example["valid"]:
        assert not errors, [error.message for error in errors]
        return
    assert errors, f"{example['case_id']}: expected validation failure"
    if "expected_error_path" in example:
        expected = tuple(example["expected_error_path"].split("/"))
        assert expected in _error_paths(errors), _error_paths(errors)
    if "expected_error_path_prefix" in example:
        prefix = tuple(example["expected_error_path_prefix"].split("/"))
        paths = _error_paths(errors)
        assert any(path[: len(prefix)] == prefix for path in paths), paths
    if "expected_error_contains" in example:
        messages = "\n".join(error.message for error in errors)
        assert example["expected_error_contains"] in messages, messages


def test_every_contract_json_document_parses() -> None:
    documents = list(CONTRACTS.rglob("*.json"))
    assert documents
    for path in documents:
        _load_json(path)


def test_every_schema_is_valid_draft_2020_12(schema_files: dict[str, dict[str, Any]]) -> None:
    assert schema_files
    for name, schema in schema_files.items():
        Draft202012Validator.check_schema(schema)
        assert schema["$schema"].endswith("/2020-12/schema"), name


def test_robot_catalog_contains_the_first_capability_set() -> None:
    robot = _load_json(CAP_DIR / "robot-capabilities-v1.json")
    ids = {entry["id"]: entry for entry in robot["capabilities"]}
    assert [cid for cid in (
        "status.battery",
        "status.pose",
        "navigation.status",
    ) if cid in ids] == ["status.battery", "status.pose", "navigation.status"]
    for cid in (
        "locomotion.velocity",
        "locomotion.stop",
        "navigation.goal",
        "navigation.cancel",
    ):
        assert cid in ids
    velocity_params = ids["locomotion.velocity"]["params"]
    assert "wz_radps" in velocity_params
    assert velocity_params["wz_radps"]["unit"] == "rad/s"
    assert velocity_params["wz_radps"]["minimum"] == -3.141592653589793
    assert velocity_params["wz_radps"]["maximum"] == 3.141592653589793
    emergency = ids["emergency_stop"]
    assert emergency["callable"] is False
    assert emergency["forbidden_in_mission_steps"] is True
    assert emergency["forbidden_in_plan_steps"] is True
    media = _load_json(CAP_DIR / "media-capabilities-v1.json")
    assert {c["id"] for c in media["capabilities"]} == {
        "media.capture_still",
        "media.record_clip",
        "artifact.collect_logs",
    }


def test_forbidden_angular_unit_token_is_absent_from_contracts() -> None:
    # The banned rotations-per-second parameter name must not appear even
    # in negative fixtures; the canonical angular parameter is wz_radps.
    # Build the banned literal from parts so this guard itself is not a hit
    # in repository-wide scans for the forbidden name.
    banned_unit_name = "wz_" + "rps"
    for path in CONTRACTS.rglob("*"):
        if path.is_file() and path.suffix in {".json", ".md"}:
            assert banned_unit_name not in path.read_text(encoding="utf-8"), path


def test_canonical_hash_vectors_match_implementation() -> None:
    vectors = _load_json(VECTORS / "canonical-hash.json")
    catalogs = load_standard_catalogs()
    hashes: dict[str, str] = {}
    for case in vectors["cases"]:
        case_id = case["case_id"]
        short_id = "-".join(case_id.split("-")[:2])
        if case["kind"] == "invalid":
            expected = ERROR_BY_KIND[case["expected_error"]]
            call = case["calls"][0]
            with pytest.raises(expected):
                prepare_call(
                    call["capability"], call["device_id"], call["params"], catalogs
                )
            continue
        for call in case["calls"]:
            prepared = prepare_call(
                call["capability"], call["device_id"], call["params"], catalogs
            )
            if "canonical" in case:
                assert prepared.canonical == case["canonical"], case_id
                assert prepared.canonical_hash == case["expected_sha256"], case_id
                hashes[case_id] = prepared.canonical_hash
                hashes[short_id] = prepared.canonical_hash
        for angle in case.get("angle_vectors", []):
            assert normalize_angle(angle["input"]) == pytest.approx(
                angle["expected"], abs=1e-12
            ), (case_id, angle)
        if "must_differ_from_case" in case:
            assert hashes[short_id] != hashes[case["must_differ_from_case"]], case_id


def test_capability_catalog_plan_examples(
    schema_files: dict[str, dict[str, Any]], registry: Registry
) -> None:
    vectors = _load_json(VECTORS / "capability-catalog.json")
    for example in vectors["plan_examples"]:
        _assert_example(example, schema_files, registry)


def test_stored_v1_plan_is_valid_under_frozen_schema_but_not_latest(
    schema_files: dict[str, dict[str, Any]], registry: Registry
) -> None:
    vectors = _load_json(VECTORS / "capability-catalog.json")
    stored = next(
        ex["instance"]
        for ex in vectors["plan_examples"]
        if ex["case_id"] == "PLAN-V1-STORED-VALID-01"
    )
    v1_validator = _validator("plan-envelope-v1.schema.json", schema_files, registry)
    assert not list(v1_validator.iter_errors(stored))
    latest_validator = _validator("plan-envelope.schema.json", schema_files, registry)
    errors = list(latest_validator.iter_errors(stored))
    assert errors
    assert ("schema_version",) in _error_paths(errors)


def test_discovered_devices_use_only_catalog_capabilities() -> None:
    vectors = _load_json(VECTORS / "capability-catalog.json")
    catalogs = load_standard_catalogs()
    known = {
        capability.identifier
        for catalog in catalogs.values()
        for capability in catalog.capabilities.values()
    }
    for device in vectors["discovered_devices"]:
        assert device["device_id"]
        for capability_id in device["capabilities"]:
            assert capability_id in known, (device["device_id"], capability_id)


@pytest.mark.parametrize("group", EXAMPLE_GROUPS)
def test_example_vectors(
    group: str,
    schema_files: dict[str, dict[str, Any]],
    registry: Registry,
) -> None:
    vectors = _load_json(VECTORS / "mission-examples.json")
    for example in vectors[group]:
        _assert_example(example, schema_files, registry)


def test_state_mapping_matches_section_4_4_and_catalog() -> None:
    table = _load_json(VECTORS / "state-mapping.json")
    assert table["canonical_states"] == list(CANONICAL_GOAL_STATES)
    by_state = {row["canonical"]: row for row in table["mappings"]}
    assert list(by_state) == list(CANONICAL_GOAL_STATES)
    assert by_state["accepted"]["robot_goal_statuses"] == ["accepted"]
    assert by_state["accepted"]["fleet_job_states"] == ["DISPATCHED"]
    assert by_state["executing"]["robot_goal_statuses"] == ["executing"]
    assert by_state["executing"]["fleet_job_states"] == ["RUNNING"]
    assert by_state["succeeded"]["fleet_job_states"] == ["SUCCEEDED"]
    assert by_state["failed"]["robot_goal_statuses"] == ["aborted", "rejected"]
    assert by_state["failed"]["fleet_job_states"] == ["FAILED", "TIMEOUT"]
    assert by_state["canceled"]["robot_goal_statuses"] == ["canceled", "canceling"]
    assert by_state["canceled"]["fleet_job_states"] == ["CANCELED"]
    robot = _load_json(CAP_DIR / "robot-capabilities-v1.json")
    nav_status = next(
        c for c in robot["capabilities"] if c["id"] == "navigation.status"
    )
    assert nav_status["response"]["properties"]["state"]["enum"] == list(
        CANONICAL_GOAL_STATES
    )


def test_two_brand_render_vectors_share_one_canonical_hash() -> None:
    catalog_vectors = _load_json(VECTORS / "capability-catalog.json")
    hash_vectors = _load_json(VECTORS / "canonical-hash.json")
    ch04 = next(c for c in hash_vectors["cases"] if c["case_id"].startswith("CH-04"))
    render = catalog_vectors["adapter_render_vectors"][0]
    assert render["canonical_case_id"] == ch04["case_id"]
    assert render["expected_sha256"] == ch04["expected_sha256"]
    assert render["canonical"] == ch04["canonical"]
    prepared = prepare_call(
        render["capability"], render["device_id"], dict(render["canonical_params"])
    )
    assert prepared.canonical == render["canonical"]
    assert prepared.canonical_hash == render["expected_sha256"]
    brands = render["renders"]
    assert len(brands) == 2
    assert brands[0]["wire"] != brands[1]["wire"]
    assert {brand["brand"] for brand in brands} == {"brand-a", "brand-b"}
