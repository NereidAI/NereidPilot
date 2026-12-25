# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""HTTP API tests: Sage gate blocks dispatch; audit parity; test UI."""

from fastapi.testclient import TestClient

from nereidpilot.app import app

client = TestClient(app)


def test_health() -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_read_only_plan_is_dispatched() -> None:
    response = client.post("/plans", json={"intent": "List devices"})
    assert response.status_code == 200
    body = response.json()
    assert body["dispatched"] is True
    assert body["dispatch_status"] == "QUEUED"
    assert body["plan"]["sage_evaluation"]["result"] == "allow"


def test_write_plan_is_held_not_dispatched() -> None:
    response = client.post("/plans", json={"intent": "Invoke the pump"})
    body = response.json()
    assert body["dispatched"] is False
    assert body["plan"]["sage_evaluation"]["result"] == "confirm_required"


def test_audit_records_plan_id_and_decision() -> None:
    client.post("/plans", json={"intent": "List devices"})
    records = client.get("/audit").json()
    assert records
    record = records[0]
    assert record["plan_id"]
    assert record["decision_id"]
    assert record["decision_version"] == 1
    assert "timestamp" in record


def test_ui_served_at_root() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "NereidPilot" in response.text
    assert 'id="intent"' in response.text
