# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Contract tests: schema, meta-tool catalogue, edge bounds."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from nereidpilot.catalogue import load_catalogue
from nereidpilot.plan import build_plan, step_for
from nereidpilot.sage import FakeSageClient, SageEvaluation

ROOT = Path(__file__).resolve().parents[1]


def test_schema_is_valid_json_schema() -> None:
    schema = json.loads((ROOT / "contracts/plan-envelope.schema.json").read_text())
    Draft202012Validator.check_schema(schema)


def test_catalogue_read_only_matches_schema() -> None:
    schema = json.loads((ROOT / "contracts/plan-envelope.schema.json").read_text())
    tools_in_schema = set(
        schema["properties"]["steps"]["items"]["properties"]["tool"]["enum"]
    )
    catalogue = load_catalogue()
    assert set(catalogue) == tools_in_schema
    assert catalogue["invoke_device"].read_only is False
    assert all(catalogue[name].read_only for name in catalogue if name != "invoke_device")


def test_build_plan_rejects_read_only_mismatch() -> None:
    step = step_for("list_devices", {}, 1)
    # Tamper: claim a read-only tool is a write.
    bad = step.model_copy(update={"read_only": False, "confirmation_required": True})
    try:
        build_plan("x", [bad], FakeSageClient().evaluate)
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_build_plan_pins_sage_evaluation() -> None:
    evaluation = SageEvaluation("dec-1", 2, "allow", "trace/1")
    plan = build_plan("list devices", [step_for("list_devices", {}, 1)], evaluation)
    assert plan.sage_evaluation == evaluation.as_dict()
    assert plan.constraints.local_model_only is True
    assert plan.constraints.max_steps <= 3
