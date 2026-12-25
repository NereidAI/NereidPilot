# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""SSO mode 1 (NS-federated tickets) for NereidPilot.

Flow (SSO standard §4): browser -> NS ``/auth/enter/nereidpilot`` ->
product callback ``/auth/ns-callback`` -> server-to-server ticket verify
against NS -> JIT local user -> signed product session cookie. The
browser never sees IdP tokens; tickets are single-use, 30-second,
audience-bound (enforced by NS at verify time).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

SESSION_COOKIE = "pilot_session"
DEFAULT_ROLES = ["user"]


@dataclass(frozen=True)
class Identity:
    """Identity snapshot carried by an NS ticket."""

    sub: str
    email: str | None
    name: str | None
    preferred_username: str | None
    roles: list[str]


@dataclass(frozen=True)
class SsoConfig:
    """SSO configuration from environment (deployment, not code)."""

    mode: str  # "ns" | "local"
    ns_base_url: str
    client_id: str
    client_secret: str
    callback_path: str = "/auth/ns-callback"


def load_config(env: dict[str, str] | None = None) -> SsoConfig:
    """Resolve SSO config; ``local`` is the dev break-glass mode."""
    env = env if env is not None else dict(os.environ)
    mode = env.get("SSO_MODE", "local")
    return SsoConfig(
        mode=mode,
        ns_base_url=env.get("NS_BASE_URL", "").rstrip("/"),
        client_id=env.get("NS_CLIENT_ID", "nereidpilot"),
        client_secret=env.get("NS_CLIENT_SECRET", ""),
        callback_path=env.get("SSO_CALLBACK_PATH", "/auth/ns-callback"),
    )


def verify_ticket(config: SsoConfig, ticket: str) -> Identity:
    """Exchange a ticket server-to-server against NS; raises on failure."""
    response = httpx.post(
        f"{config.ns_base_url}/api/v1/auth/ticket/verify",
        headers={
            "X-NS-Client-Id": config.client_id,
            "X-NS-Client-Secret": config.client_secret,
        },
        json={"ticket": ticket},
        timeout=10.0,
    )
    response.raise_for_status()
    identity = response.json()["identity"]
    return Identity(
        sub=identity["sub"],
        email=identity.get("email"),
        name=identity.get("name"),
        preferred_username=identity.get("preferred_username"),
        roles=identity.get("roles") or list(DEFAULT_ROLES),
    )


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def sign_session(secret: str, identity: Identity, ttl_seconds: int = 8 * 3600) -> str:
    """Mint a signed, expiring product session token (HMAC-SHA256)."""
    payload = {
        "sub": identity.sub,
        "email": identity.email,
        "name": identity.name,
        "preferred_username": identity.preferred_username,
        "roles": identity.roles,
        "exp": int(time.time()) + ttl_seconds,
    }
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    signature = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def read_session(secret: str, token: str | None) -> Identity | None:
    """Validate a session token; returns None on any tamper/expiry."""
    if not token or "." not in token:
        return None
    body, signature = token.rsplit(".", 1)
    expected = hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    if payload.get("exp", 0) < int(time.time()):
        return None
    return Identity(
        sub=payload["sub"],
        email=payload.get("email"),
        name=payload.get("name"),
        preferred_username=payload.get("preferred_username"),
        roles=payload.get("roles") or list(DEFAULT_ROLES),
    )


def safe_redirect_to(value: str | None) -> str:
    """Validate ``to`` as a same-origin relative path; default ``/``."""
    if not value or not value.startswith("/") or value.startswith("//"):
        return "/"
    if urlparse(value).scheme or urlparse(value).netloc:
        return "/"
    return value


def jit_user(store: Any, identity: Identity) -> None:
    """Upsert the local user keyed by ``sub`` (called on every login)."""
    upsert = getattr(store, "upsert_user", None)
    if upsert is not None:
        upsert(identity)
