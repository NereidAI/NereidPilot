# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Artifact/blob reference helpers (no credentials in persisted records).

Events and audit records carry ``artifact://`` or ``blob://`` references
and hashes only. Short-lived signed download URLs are consumed in memory
and must never be persisted or echoed into audit/wire records; the
redaction helper also strips query signatures from diagnostic URLs.
"""

from __future__ import annotations

from urllib.parse import urlsplit, urlunsplit


class ArtifactReferenceError(ValueError):
    """An artifact reference is malformed or carries secret material."""


def validate_artifact_ref(reference: str) -> str:
    """Validate and return a persistence-safe artifact/blob reference.

    Accepts ``artifact://<id>`` or ``blob://<key>`` only, with no userinfo,
    query string or fragment (signed URL secrets are not references).
    """
    if not isinstance(reference, str) or "://" not in reference:
        raise ArtifactReferenceError("artifact reference must use artifact:// or blob://")
    parsed = urlsplit(reference)
    if parsed.scheme not in {"artifact", "blob"}:
        raise ArtifactReferenceError(
            f"unsupported artifact reference scheme {parsed.scheme!r}"
        )
    if not parsed.netloc and not parsed.path.strip("/"):
        raise ArtifactReferenceError("artifact reference requires an id/key")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ArtifactReferenceError(
            "artifact reference must not contain credentials, query secrets or fragments"
        )
    return reference


def artifact_reference(artifact_id: str, storage_key: str = "") -> str:
    """Build a safe reference from an artifact id or Link blob key."""
    if storage_key:
        return validate_artifact_ref(f"blob://{storage_key.lstrip('/')}")
    if not artifact_id:
        raise ArtifactReferenceError("artifact_id is required")
    return validate_artifact_ref(f"artifact://{artifact_id}")


def artifact_ref_from_manifest(manifest: dict[str, object]) -> str:
    """Extract a safe reference from an artifact-v1 manifest-like object."""
    storage = manifest.get("storage")
    if isinstance(storage, dict):
        key = str(storage.get("key") or "")
        if key and storage.get("provider") == "link-blob":
            return artifact_reference("", storage_key=key)
    artifact_id = str(manifest.get("artifact_id") or "")
    return artifact_reference(artifact_id)


def redact_signed_url(url: str) -> str:
    """Strip userinfo, query and fragment from a signed URL for diagnostics."""
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return urlunsplit((parsed.scheme, host, parsed.path, "", ""))


_SAFE_ARTIFACT_KEYS = (
    "artifact_id",
    "sha256",
    "kind",
    "size_bytes",
    "content_type",
    "retention_class",
    "tenant_id",
    "device_id",
    "edge_id",
    "mission_id",
    "correlation",
)


def _safe_artifact_ref_string(raw: object) -> str:
    value = str(raw or "").strip()
    if not value:
        return ""
    try:
        return validate_artifact_ref(value)
    except ArtifactReferenceError:
        return ""


def sanitize_artifact_refs(raw_items: object) -> list[dict[str, object]]:
    """Return persistence-safe artifact references derived from event data.

    Only ``artifact://``/``blob://`` references and non-secret manifest
    fields are kept. Signed URLs, query strings, tokens and arbitrary URL
    fields are dropped rather than stored in steps, tool calls, reports or
    audit records.
    """
    if not isinstance(raw_items, list):
        return []
    safe: list[dict[str, object]] = []
    seen: set[str] = set()
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        artifact_id = str(item.get("artifact_id") or item.get("id") or "").strip()
        ref_candidates = (
            item.get("ref"),
            item.get("reference"),
            item.get("storage_ref"),
            item.get("uri"),
        )
        reference = ""
        for candidate in ref_candidates:
            reference = _safe_artifact_ref_string(candidate)
            if reference:
                break
        storage = item.get("storage")
        if not reference and isinstance(storage, dict):
            key = str(storage.get("key") or "").strip().lstrip("/")
            if key:
                reference = _safe_artifact_ref_string(f"blob://{key}")
        if not reference:
            for candidate in (item.get("url"), item.get("signed_url")):
                reference = _safe_artifact_ref_string(candidate)
                if reference:
                    break
        if not reference and artifact_id:
            try:
                reference = artifact_reference(artifact_id)
            except ArtifactReferenceError:
                reference = ""
        if not artifact_id and reference.startswith("artifact://"):
            artifact_id = reference.removeprefix("artifact://")
        if not artifact_id and not reference:
            continue
        marker = artifact_id or reference
        if marker in seen:
            continue
        seen.add(marker)
        entry: dict[str, object] = {"artifact_id": artifact_id, "ref": reference}
        for key in _SAFE_ARTIFACT_KEYS:
            if key == "artifact_id" or key not in item:
                continue
            value = item.get(key)
            if value is None:
                continue
            if key == "sha256":
                digest = str(value).strip().lower()
                if len(digest) == 64 and all(ch in "0123456789abcdef" for ch in digest):
                    entry["sha256"] = digest
                continue
            if key == "size_bytes":
                numeric = isinstance(value, (int, float)) and not isinstance(
                    value, bool
                )
                if numeric or (isinstance(value, str) and value.isdigit()):
                    entry["size_bytes"] = int(value)
                continue
            if key == "correlation":
                if isinstance(value, dict):
                    entry["correlation"] = {
                        str(k): str(v) for k, v in value.items() if v is not None
                    }
                continue
            entry[key] = str(value)
        safe.append(entry)
    return safe
