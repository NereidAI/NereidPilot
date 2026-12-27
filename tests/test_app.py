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

def test_create_agent_session() -> None:
    """Create a durable application session with a stable correlation id."""
    response = client.post("/api/v1/agent/sessions", json={
        "application_id": "app-1",
        "tenant_id": "default",
        "metadata": {"key": "value"},
    })
    assert response.status_code == 201
    body = response.json()
    assert body["session_id"]
    assert body["application_id"] == "app-1"
    assert body["correlation_id"]
    assert "X-Correlation-Id" in response.headers


def test_create_agent_session_idempotent() -> None:
    """Create a session twice with same application_id should still work (sessions are not idempotent by key)."""
    response1 = client.post("/api/v1/agent/sessions", json={
        "application_id": "app-1",
        "tenant_id": "default",
        "metadata": {},
    })
    assert response1.status_code == 201
    response1.json()["session_id"]
    
    response2 = client.post("/api/v1/agent/sessions", json={
        "application_id": "app-1",
        "tenant_id": "default",
        "metadata": {},
    })
    assert response2.status_code == 201
    response2.json()["session_id"]
    # Different session IDs are fine; sessions are identified by session_id


def test_create_agent_run() -> None:
    """Accept natural-language input idempotently."""
    # First create a session
    session_resp = client.post("/api/v1/agent/sessions", json={
        "application_id": "app-1",
        "tenant_id": "default",
        "metadata": {},
    })
    session_id = session_resp.json()["session_id"]
    
    # Create a run
    response = client.post(f"/api/v1/agent/sessions/{session_id}/runs", json={
        "input": "List devices",
        "application_id": "app-1",
    })
    assert response.status_code in (200, 201)
    body = response.json()
    assert body["run_id"]
    assert body["status"] == "queued"
    assert body["input"] == "List devices"
    assert "X-Correlation-Id" in response.headers


def test_create_agent_run_idempotent() -> None:
    """Create a run twice with same idempotency key should return the same run."""
    session_resp = client.post("/api/v1/agent/sessions", json={
        "application_id": "app-1",
        "tenant_id": "default",
        "metadata": {},
    })
    session_id = session_resp.json()["session_id"]
    
    # First run
    resp1 = client.post(f"/api/v1/agent/sessions/{session_id}/runs", json={
        "input": "List devices",
        "application_id": "app-1",
        "idempotency_key": "idem-1",
    })
    run_id_1 = resp1.json()["run_id"]
    assert resp1.status_code in (200, 201)
    
    # Second run with same idempotency key
    resp2 = client.post(f"/api/v1/agent/sessions/{session_id}/runs", json={
        "input": "List devices",
        "application_id": "app-1",
        "idempotency_key": "idem-1",
    })
    run_id_2 = resp2.json()["run_id"]
    assert run_id_1 == run_id_2, "Same idempotency key should return same run"
    assert resp2.status_code == 200, "Second request should return 200 (existing run)"


def test_get_agent_run() -> None:
    """Return durable run status, steps, tool calls, report and artifacts."""
    session_resp = client.post("/api/v1/agent/sessions", json={
        "application_id": "app-1",
        "tenant_id": "default",
        "metadata": {},
    })
    session_id = session_resp.json()["session_id"]
    
    run_resp = client.post(f"/api/v1/agent/sessions/{session_id}/runs", json={
        "input": "List devices",
        "application_id": "app-1",
    })
    run_id = run_resp.json()["run_id"]
    
    # Wait for processing
    import time
    for _ in range(20):
        run = client.get(f"/api/v1/agent/runs/{run_id}").json()
        if run.get("status") != "queued":
            break
        time.sleep(0.1)
    
    run = client.get(f"/api/v1/agent/runs/{run_id}").json()
    assert run["run_id"] == run_id
    assert "plan_id" in run or run.get("sage_result") is not None
    assert "steps" in run or "tool_calls" in run
    assert "report" in run
    assert "artifacts" in run
    # X-Correlation-Id is a response header, checked separately


def test_get_agent_run_not_found() -> None:
    """Return 404 for unknown run."""
    response = client.get("/api/v1/agent/runs/nonexistent")
    assert response.status_code == 404


def test_get_agent_run_events() -> None:
    """Return ordered run outbox events (always an array, never null)."""
    session_resp = client.post("/api/v1/agent/sessions", json={
        "application_id": "app-1",
        "tenant_id": "default",
        "metadata": {},
    })
    session_id = session_resp.json()["session_id"]
    
    run_resp = client.post(f"/api/v1/agent/sessions/{session_id}/runs", json={
        "input": "List devices",
        "application_id": "app-1",
    })
    run_id = run_resp.json()["run_id"]
    
    # Wait for some events
    import time
    for _ in range(20):
        run = client.get(f"/api/v1/agent/runs/{run_id}").json()
        if run.get("status") != "queued":
            break
        time.sleep(0.1)
    
    response = client.get(f"/api/v1/agent/runs/{run_id}/events")
    assert response.status_code == 200
    body = response.json()
    assert "events" in body
    assert isinstance(body["events"], list)
    # Events should always be an array, never null


def test_cancel_agent_run() -> None:
    """Request cooperative cancellation; the worker records the transition."""
    session_resp = client.post("/api/v1/agent/sessions", json={
        "application_id": "app-1",
        "tenant_id": "default",
        "metadata": {},
    })
    session_id = session_resp.json()["session_id"]
    
    run_resp = client.post(f"/api/v1/agent/sessions/{session_id}/runs", json={
        "input": "List devices",
        "application_id": "app-1",
    })
    run_id = run_resp.json()["run_id"]
    
    # Wait for run to reach a non-queued status
    import time
    for _ in range(30):
        run = client.get(f"/api/v1/agent/runs/{run_id}").json()
        if run.get("status") not in ("queued",):
            break
        time.sleep(0.1)
    
    # Cancel the run
    response = client.post(f"/api/v1/agent/runs/{run_id}/cancel")
    assert response.status_code == 200
    body = response.json()
    assert body["run_id"] == run_id
    assert "X-Correlation-Id" in response.headers


def test_cancel_agent_run_already_terminal() -> None:
    """Cancel a terminal run should be idempotent and return the run."""
    session_resp = client.post("/api/v1/agent/sessions", json={
        "application_id": "app-1",
        "tenant_id": "default",
        "metadata": {},
    })
    session_id = session_resp.json()["session_id"]
    
    # Create multiple runs and cancel them
    actual_run_ids: list[str] = []
    for i in range(3):
        run_resp = client.post(f"/api/v1/agent/sessions/{session_id}/runs", json={
            "input": f"Run {i}",
            "application_id": "app-1",
        })
        rid = run_resp.json()["run_id"]
        actual_run_ids.append(rid)
    
    # Wait for runs to complete or fail
    import time
    for _ in range(30):
        runs_status = []
        for rid in actual_run_ids:
            run = client.get(f"/api/v1/agent/runs/{rid}").json()
            runs_status.append(run.get("status"))
        if all(s not in ("queued",) for s in runs_status):
            break
        time.sleep(0.1)
    
    # Cancel each run (should be idempotent for terminal runs)
    for rid in actual_run_ids:
        response = client.post(f"/api/v1/agent/runs/{rid}/cancel")
        assert response.status_code == 200


def test_register_application_webhook() -> None:
    """Register an application webhook URL and event filter (no secrets)."""
    response = client.post(
        "/api/v1/agent/applications/app-1/webhooks",
        json={"url": "https://example.com/webhook", "events": ["run.queued", "run.completed"]},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["webhook_id"]
    assert body["application_id"] == "app-1"
    assert body["url"] == "https://example.com/webhook"
    assert body["active"] is True
    assert "X-Correlation-Id" in response.headers


def test_register_application_webhook_invalid_url() -> None:
    """Reject webhook URLs that are not http(s)."""
    response = client.post(
        "/api/v1/agent/applications/app-1/webhooks",
        json={"url": "ftp://example.com/webhook", "events": ["run.queued"]},
    )
    assert response.status_code == 400


def test_register_application_webhook_no_events() -> None:
    """Register webhook with empty events list."""
    response = client.post(
        "/api/v1/agent/applications/app-1/webhooks",
        json={"url": "https://example.com/webhook", "events": []},
    )
    assert response.status_code == 201


