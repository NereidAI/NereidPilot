# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Contract tests: schema, meta-tool catalogue, edge bounds."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from nereidpilot.catalogue import (
    load_catalogue,
    load_catalogue_document,
    normalize_tool_arguments,
)
from nereidpilot.plan import Plan, build_plan, step_for, validate_plan_envelope
from nereidpilot.sage import FakeSageClient, SageEvaluation

ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "contracts"


def test_schema_is_valid_json_schema() -> None:
    schema = json.loads((CONTRACTS / "plan-envelope.schema.json").read_text())
    Draft202012Validator.check_schema(schema)


def test_frozen_v1_schema_is_valid_and_keeps_four_tools() -> None:
    schema = json.loads((CONTRACTS / "plan-envelope-v1.schema.json").read_text())
    Draft202012Validator.check_schema(schema)
    assert schema["$id"].endswith("plan-envelope-v1.schema.json")
    assert schema["properties"]["schema_version"]["const"] == 1
    assert schema["properties"]["steps"]["items"]["properties"]["tool"]["enum"] == [
        "describe_fleet",
        "list_devices",
        "get_device_functions",
        "invoke_device",
    ]


def test_latest_schema_is_version_2_with_five_tools() -> None:
    schema = json.loads((CONTRACTS / "plan-envelope.schema.json").read_text())
    assert schema["properties"]["schema_version"]["const"] == 2
    assert schema["properties"]["steps"]["items"]["properties"]["tool"]["enum"] == [
        "describe_fleet",
        "list_devices",
        "get_device_functions",
        "query_device",
        "invoke_device",
    ]


def test_catalogue_document_is_version_2_with_exactly_five_tools() -> None:
    document = load_catalogue_document()
    assert document["version"] == 2
    assert [tool["name"] for tool in document["tools"]] == [
        "describe_fleet",
        "list_devices",
        "get_device_functions",
        "query_device",
        "invoke_device",
    ]
    query = next(tool for tool in document["tools"] if tool["name"] == "query_device")
    invoke = next(tool for tool in document["tools"] if tool["name"] == "invoke_device")
    assert query["read_only"] is True
    assert query["required"] == ["device_id", "capability"]
    assert set(query["parameters"]) == {"device_id", "capability", "args"}
    assert invoke["read_only"] is False
    assert "args" in invoke["parameters"]
    assert "params" not in invoke["parameters"]


def test_catalogue_read_only_matches_schema() -> None:
    schema = json.loads((CONTRACTS / "plan-envelope.schema.json").read_text())
    tools_in_schema = set(
        schema["properties"]["steps"]["items"]["properties"]["tool"]["enum"]
    )
    catalogue = load_catalogue()
    assert set(catalogue) == tools_in_schema
    assert catalogue["invoke_device"].read_only is False
    assert catalogue["query_device"].read_only is True
    assert all(
        catalogue[name].read_only
        for name in catalogue
        if name not in {"invoke_device"}
    )


def test_invoke_params_v1_alias_normalizes_to_args() -> None:
    legacy = normalize_tool_arguments(
        "invoke_device",
        {"device_id": "dev-1", "function": "navigation.goal", "params": {"x_m": 1}},
    )
    assert legacy == {
        "device_id": "dev-1",
        "function": "navigation.goal",
        "args": {"x_m": 1},
    }
    # A present v2 args member wins over the legacy alias.
    modern = normalize_tool_arguments(
        "invoke_device", {"args": {"a": 1}, "params": {"b": 2}}
    )
    assert modern["args"] == {"a": 1}
    assert "params" in modern
    # Read-only tool calls are copied unchanged.
    query = normalize_tool_arguments("query_device", {"capability": "status.battery"})
    assert query == {"capability": "status.battery"}


def test_plan_model_accepts_schema_versions_1_and_2() -> None:
    base = {
        "plan_id": "plan-compat-1",
        "issued_by": "nereidpilot",
        "sage_evaluation": {
            "decision_id": "dec-1",
            "version": 1,
            "result": "allow",
            "trace_ref": "trace/1",
        },
        "steps": [
            {
                "step_id": "s1",
                "tool": "list_devices",
                "args": {},
                "read_only": True,
                "confirmation_required": False,
            }
        ],
        "constraints": {
            "max_steps": 3,
            "deadline": "2026-12-27T10:00:00Z",
            "local_model_only": True,
        },
    }
    v1 = Plan.model_validate({**base, "schema_version": 1})
    v2 = Plan.model_validate({**base, "schema_version": 2})
    assert v1.schema_version == 1
    assert v2.schema_version == 2
    validate_plan_envelope(v1.model_dump(exclude_none=True))
    validate_plan_envelope(v2.model_dump(exclude_none=True))
    with pytest.raises(ValueError, match="unsupported plan schema_version"):
        validate_plan_envelope({**base, "schema_version": 9})


def test_build_plan_emits_version_2_query_step() -> None:
    evaluation = SageEvaluation("dec-1", 1, "allow", "trace/1")
    step = step_for(
        "query_device",
        {
            "device_id": "dev-neutral-01",
            "capability": "status.battery",
            "args": {},
        },
        1,
    )
    plan = build_plan("query battery", [step], evaluation)
    assert plan.schema_version == 2
    assert plan.steps[0].read_only is True
    assert plan.steps[0].confirmation_required is False


def test_build_plan_rejects_read_only_mismatch() -> None:
    step = step_for("list_devices", {}, 1)
    # Tamper: claim a read-only tool is a write.
    bad = step.model_copy(update={"read_only": False, "confirmation_required": True})
    with pytest.raises(ValueError):
        build_plan("x", [bad], FakeSageClient().evaluate)


def test_build_plan_pins_sage_evaluation() -> None:
    evaluation = SageEvaluation("dec-1", 2, "allow", "trace/1")
    plan = build_plan("list devices", [step_for("list_devices", {}, 1)], evaluation)
    assert plan.sage_evaluation == evaluation.as_dict()
    assert plan.constraints.local_model_only is True
    assert plan.constraints.max_steps <= 3
