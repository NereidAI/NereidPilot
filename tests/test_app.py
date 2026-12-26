# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""HTTP API tests: Sage gate blocks dispatch; audit parity; test UI."""

from fastapi.testclient import TestClient

from nereidpilot.app import app

client = TestClient(app)


def test_health() -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/healthz").json() == {"status": "ok"}


def test_ping() -> None:
    assert client.get("/ping").text == "pong"


def test_readyz() -> None:
    assert client.get("/readyz").json() == {"status": "ready"}


def test_predictor_test_reports_failure() -> None:
    response = client.post(
        "/predictors/test",
        json={"base_url": "http://127.0.0.1:59999/v1", "model": "gpt-4o"},
    )
    assert response.status_code == 200
    assert response.json()["ok"] is False


def test_openapi_yaml() -> None:
    response = client.get("/openapi.yaml")
    assert response.status_code == 200
    assert "openapi:" in response.text
    assert "/plans" in response.text


def test_metrics() -> None:
    client.post("/plans", json={"intent": "List devices"})
    body = client.get("/metrics").text
    assert "nereidpilot_plans_total" in body
    assert 'nereidpilot_plans_by_sage_result{result="allow"}' in body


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


def test_get_plan_detail_returns_plan_and_audit() -> None:
    created = client.post("/plans", json={"intent": "List devices"}).json()
    plan_id = created["plan"]["plan_id"]
    detail = client.get(f"/plans/{plan_id}").json()
    assert detail["plan"]["plan_id"] == plan_id
    assert detail["plan"]["steps"][0]["tool"] == "list_devices"
    assert detail["intent"] == "List devices"
    assert detail["audit"]["plan_id"] == plan_id
    assert client.get("/plans/nope").status_code == 404


def test_ui_served_at_root() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "NereidPilot" in response.text
    assert 'id="intent"' in response.text
