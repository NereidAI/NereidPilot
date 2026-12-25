# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""SSO ticket callback + session tests (SSO standard §4.4)."""

import pytest
from fastapi.testclient import TestClient

import nereidpilot.app as app_module
from nereidpilot.app import app
from nereidpilot.auth import SESSION_COOKIE, Identity, sign_session


@pytest.fixture(autouse=True)
def _local_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force local mode for these tests, independent of environment."""
    monkeypatch.setenv("SSO_MODE", "local")


def test_me_returns_local_identity() -> None:
    assert TestClient(app).get("/auth/me").status_code == 200


def test_session_roundtrip() -> None:
    identity = Identity(
        sub="u1", email="a@example.com", name="A", preferred_username="a", roles=["operator"]
    )
    token = sign_session("secret", identity)
    assert app_module.read_session("secret", token) == identity
    assert app_module.read_session("secret", token + "x") is None


def test_safe_redirect_rejects_open_redirect() -> None:
    assert app_module.safe_redirect_to("//evil.example") == "/"
    assert app_module.safe_redirect_to("https://evil.example") == "/"
    assert app_module.safe_redirect_to("/audit") == "/audit"


def test_ns_callback_mints_session(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_verify(_config: object, _ticket: str) -> Identity:
        return Identity(
            sub="u1", email="a@example.com", name="A", preferred_username="a", roles=["operator"]
        )

    monkeypatch.setattr(app_module, "verify_ticket", fake_verify)
    client = TestClient(app, follow_redirects=False)
    response = client.get("/auth/ns-callback?ticket=abc&to=/audit")
    assert response.status_code == 302
    assert response.headers["location"] == "/audit"
    assert SESSION_COOKIE in response.headers.get("set-cookie", "")
