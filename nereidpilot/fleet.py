# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""NereidFleet client: devices, snapshots, WorkRequests, allocation, WorkSets.

Paths align with the current NereidFleet northbound API:
``/v1/devices``, ``/v1/devices/{id}/snapshots``, ``/v1/work-requests``,
``/v1/allocation/plan``, ``/v1/work-sets`` and ``/v1/assignments/{id}``.
Pilot never implements Fleet's allocator or ledger; it consumes allocation
results and records assignment reasons. Unset configuration uses the safe
in-memory fake. No hostname or token is hard-coded here.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import uuid4

import httpx


class FleetError(RuntimeError):
    """Fleet call failed or returned an unusable response."""


class FleetAllocationError(FleetError):
    """Fleet allocation found no eligible device; carries candidate report."""

    def __init__(self, message: str, assignment: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.assignment = assignment


class FleetClient(Protocol):
    """Narrow Fleet northbound interface used by Pilot grounding/work."""

    def list_devices(self, *, correlation_id: str = "") -> list[dict[str, Any]]: ...

    def get_device(
        self, device_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None: ...

    def list_device_snapshots(
        self, device_id: str, *, correlation_id: str = ""
    ) -> list[dict[str, Any]]: ...

    def create_work_request(
        self,
        payload: dict[str, Any],
        *,
        idempotency_key: str = "",
        correlation_id: str = "",
    ) -> dict[str, Any]: ...

    def get_work_request(
        self, work_request_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None: ...

    def plan_allocation(
        self, request: dict[str, Any], *, correlation_id: str = ""
    ) -> dict[str, Any]: ...

    def create_work_set(
        self,
        payload: dict[str, Any],
        *,
        idempotency_key: str = "",
        correlation_id: str = "",
    ) -> dict[str, Any]: ...

    def get_work_set(
        self, work_set_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None: ...

    def get_assignment(
        self, assignment_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None: ...

    def create_job(
        self,
        payload: dict[str, Any],
        *,
        idempotency_key: str = "",
        correlation_id: str = "",
    ) -> dict[str, Any]: ...

    def get_job(
        self, job_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None: ...

    def cancel_job(
        self, job_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any]: ...


class HttpFleetClient:
    """HTTP Fleet client with injectable ``httpx.Client`` for tests."""

    def __init__(
        self,
        base_url: str,
        tenant_id: str = "default",
        service_token: str = "",
        client: httpx.Client | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._tenant_id = tenant_id
        self._service_token = service_token
        self._client = client or httpx.Client(timeout=30.0)

    def _headers(self, idempotency_key: str = "", correlation_id: str = "") -> dict[str, str]:
        headers: dict[str, str] = {}
        if self._service_token:
            headers["Authorization"] = f"Bearer {self._service_token}"
        if self._tenant_id:
            headers["X-Tenant-ID"] = self._tenant_id
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        if correlation_id:
            headers["X-Correlation-Id"] = correlation_id
        return headers

    @staticmethod
    def _list_from_response(data: Any) -> list[dict[str, Any]]:
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict):
            for key in ("items", "devices", "results"):
                value = data.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
        return []

    def list_devices(self, *, correlation_id: str = "") -> list[dict[str, Any]]:
        response = self._client.get(
            f"{self._base_url}/v1/devices",
            headers=self._headers(correlation_id=correlation_id),
        )
        response.raise_for_status()
        return self._list_from_response(response.json())

    def get_device(
        self, device_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None:
        response = self._client.get(
            f"{self._base_url}/v1/devices/{device_id}",
            headers=self._headers(correlation_id=correlation_id),
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        data = response.json()
        return data if isinstance(data, dict) else None

    def list_device_snapshots(
        self, device_id: str, *, correlation_id: str = ""
    ) -> list[dict[str, Any]]:
        response = self._client.get(
            f"{self._base_url}/v1/devices/{device_id}/snapshots",
            headers=self._headers(correlation_id=correlation_id),
        )
        response.raise_for_status()
        return self._list_from_response(response.json())

    def create_work_request(
        self,
        payload: dict[str, Any],
        *,
        idempotency_key: str = "",
        correlation_id: str = "",
    ) -> dict[str, Any]:
        response = self._client.post(
            f"{self._base_url}/v1/work-requests",
            json=payload,
            headers=self._headers(
                idempotency_key=idempotency_key, correlation_id=correlation_id
            ),
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise FleetError("fleet work-request response must be an object")
        return data

    def get_work_request(
        self, work_request_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None:
        response = self._client.get(
            f"{self._base_url}/v1/work-requests/{work_request_id}",
            headers=self._headers(correlation_id=correlation_id),
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        data = response.json()
        return data if isinstance(data, dict) else None

    def plan_allocation(
        self, request: dict[str, Any], *, correlation_id: str = ""
    ) -> dict[str, Any]:
        response = self._client.post(
            f"{self._base_url}/v1/allocation/plan",
            json=request,
            headers=self._headers(correlation_id=correlation_id),
        )
        if response.status_code == 409:
            body = response.json()
            assignment = body.get("assignment") if isinstance(body, dict) else None
            raise FleetAllocationError(
                "no eligible device",
                assignment if isinstance(assignment, dict) else None,
            )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise FleetError("fleet allocation response must be an object")
        return data

    def create_work_set(
        self,
        payload: dict[str, Any],
        *,
        idempotency_key: str = "",
        correlation_id: str = "",
    ) -> dict[str, Any]:
        response = self._client.post(
            f"{self._base_url}/v1/work-sets",
            json=payload,
            headers=self._headers(
                idempotency_key=idempotency_key, correlation_id=correlation_id
            ),
        )
        if response.status_code == 409:
            body = response.json()
            work_set = body.get("work_set") if isinstance(body, dict) else None
            if isinstance(work_set, dict):
                return work_set
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise FleetError("fleet work-set response must be an object")
        return data

    def get_work_set(
        self, work_set_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None:
        response = self._client.get(
            f"{self._base_url}/v1/work-sets/{work_set_id}",
            headers=self._headers(correlation_id=correlation_id),
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        data = response.json()
        return data if isinstance(data, dict) else None

    def get_assignment(
        self, assignment_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None:
        response = self._client.get(
            f"{self._base_url}/v1/assignments/{assignment_id}",
            headers=self._headers(correlation_id=correlation_id),
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        data = response.json()
        return data if isinstance(data, dict) else None

    def create_job(
        self,
        payload: dict[str, Any],
        *,
        idempotency_key: str = "",
        correlation_id: str = "",
    ) -> dict[str, Any]:
        response = self._client.post(
            f"{self._base_url}/v1/jobs",
            json=payload,
            headers=self._headers(
                idempotency_key=idempotency_key, correlation_id=correlation_id
            ),
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise FleetError("fleet job response must be an object")
        return data

    def get_job(
        self, job_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None:
        response = self._client.get(
            f"{self._base_url}/v1/jobs/{job_id}",
            headers=self._headers(correlation_id=correlation_id),
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        data = response.json()
        return data if isinstance(data, dict) else None

    def cancel_job(
        self, job_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any]:
        response = self._client.post(
            f"{self._base_url}/v1/jobs/{job_id}/cancel",
            headers=self._headers(correlation_id=correlation_id),
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise FleetError("fleet job cancel response must be an object")
        return data


class FakeFleetClient:
    """Deterministic in-memory Fleet fake used by tests and local defaults."""

    def __init__(self, devices: list[dict[str, Any]] | None = None) -> None:
        self.devices: dict[str, dict[str, Any]] = {}
        self.snapshots: dict[str, list[dict[str, Any]]] = {}
        self.work_requests: dict[str, dict[str, Any]] = {}
        self.work_sets: dict[str, dict[str, Any]] = {}
        self.assignments: dict[str, dict[str, Any]] = {}
        self.jobs: dict[str, dict[str, Any]] = {}
        self._wr_idempotency: dict[tuple[str, str], str] = {}
        self._ws_idempotency: dict[tuple[str, str], str] = {}
        self._job_idempotency: dict[tuple[str, str], str] = {}
        for device in devices or []:
            self.add_device(device)

    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat()

    def add_device(self, device: dict[str, Any]) -> None:
        """Seed/update one authoritative device record."""
        device_id = str(device.get("id") or "")
        if not device_id:
            raise FleetError("device id is required")
        self.devices[device_id] = dict(device)

    def add_snapshot(self, device_id: str, snapshot: dict[str, Any]) -> None:
        """Append one observation snapshot for a device."""
        item = dict(snapshot)
        item.setdefault("device_id", device_id)
        self.snapshots.setdefault(device_id, []).append(item)

    def list_devices(self, *, correlation_id: str = "") -> list[dict[str, Any]]:
        del correlation_id
        return [dict(item) for item in self.devices.values()]

    def get_device(
        self, device_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None:
        del correlation_id
        item = self.devices.get(device_id)
        return dict(item) if item else None

    def list_device_snapshots(
        self, device_id: str, *, correlation_id: str = ""
    ) -> list[dict[str, Any]]:
        del correlation_id
        return [dict(item) for item in self.snapshots.get(device_id, [])]

    def create_work_request(
        self,
        payload: dict[str, Any],
        *,
        idempotency_key: str = "",
        correlation_id: str = "",
    ) -> dict[str, Any]:
        del correlation_id
        if idempotency_key:
            existing_id = self._wr_idempotency.get(("default", idempotency_key))
            if existing_id and existing_id in self.work_requests:
                return dict(self.work_requests[existing_id])
        work_request_id = f"wr-{uuid4().hex[:12]}"
        now = self._now()
        record = {
            "id": work_request_id,
            "tenant_id": str(payload.get("tenant_id") or "default"),
            "application_id": str(payload.get("application_id") or ""),
            "idempotency_key": idempotency_key,
            "correlation": dict(payload.get("correlation") or {}),
            "intent_summary": str(payload.get("intent_summary") or ""),
            "desired": dict(payload.get("desired") or {}),
            "constraints": dict(payload.get("constraints") or {}),
            "status": str(payload.get("status") or "accepted"),
            "created_at": now,
            "updated_at": now,
        }
        self.work_requests[work_request_id] = record
        if idempotency_key:
            self._wr_idempotency[("default", idempotency_key)] = work_request_id
        return dict(record)

    def get_work_request(
        self, work_request_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None:
        del correlation_id
        item = self.work_requests.get(work_request_id)
        return dict(item) if item else None

    def plan_allocation(
        self, request: dict[str, Any], *, correlation_id: str = ""
    ) -> dict[str, Any]:
        del correlation_id
        required = [str(item) for item in request.get("required_capabilities") or []]
        zone = str(request.get("zone") or "")
        min_battery = int(request.get("min_battery_pct") or 0)
        candidates: list[dict[str, Any]] = []
        eligible: list[tuple[int, str]] = []
        for device_id in sorted(self.devices):
            device = self.devices[device_id]
            caps = {
                str(item.get("id"))
                if isinstance(item, dict)
                else str(item)
                for item in device.get("capabilities") or []
            }
            missing = [cap for cap in required if cap not in caps]
            reasons: list[str] = []
            if not bool(device.get("enabled", True)):
                reasons.append("device_disabled")
            if not bool(device.get("online", True)):
                reasons.append("device_offline")
            if zone and str(device.get("zone") or "") != zone:
                reasons.append("zone_mismatch")
            battery = int(device.get("battery_pct", 100))
            if battery < min_battery:
                reasons.append("battery_below_threshold")
            if missing:
                reasons.append("missing_capabilities")
            accepted = not reasons
            score = float(battery) if accepted else 0.0
            candidates.append(
                {
                    "device_id": device_id,
                    "accepted": accepted,
                    "score": score,
                    "metrics": {
                        "battery_pct": battery,
                        "missing_capabilities": missing,
                        "score": score,
                    },
                    "reject_reasons": reasons,
                }
            )
            if accepted:
                eligible.append((battery, device_id))
        assignment_id = str(request.get("assignment_id") or f"assignment-{uuid4().hex[:12]}")
        selected = ""
        if eligible:
            eligible.sort(key=lambda item: (-item[0], item[1]))
            selected = eligible[0][1]
        assignment = {
            "id": assignment_id,
            "tenant_id": str(request.get("tenant_id") or "default"),
            "work_set_id": str(request.get("work_set_id") or ""),
            "work_request_id": str(request.get("work_request_id") or ""),
            "job_id": str(request.get("job_id") or ""),
            "allocator_version": "fake-fleet-allocator/v1",
            "selected_device_id": selected,
            "candidates": candidates,
            "constraints": dict(request),
            "created_at": self._now(),
        }
        self.assignments[assignment_id] = assignment
        if not selected:
            raise FleetAllocationError("no eligible device", dict(assignment))
        return dict(assignment)

    def create_work_set(
        self,
        payload: dict[str, Any],
        *,
        idempotency_key: str = "",
        correlation_id: str = "",
    ) -> dict[str, Any]:
        del correlation_id
        if idempotency_key:
            existing_id = self._ws_idempotency.get(("default", idempotency_key))
            if existing_id and existing_id in self.work_sets:
                return dict(self.work_sets[existing_id])
        work_set_id = f"ws-{uuid4().hex[:12]}"
        now = self._now()
        record = {
            "id": work_set_id,
            "tenant_id": str(payload.get("tenant_id") or "default"),
            "work_request_id": str(payload.get("work_request_id") or ""),
            "name": str(payload.get("name") or ""),
            "objective": dict(payload.get("objective") or {}),
            "correlation": dict(payload.get("correlation") or {}),
            "aggregate_state": "allocated",
            "replanning_epoch": 0,
            "allocator_version": "fake-fleet-allocator/v1",
            "idempotency_key": idempotency_key,
            "assignments": [],
            "jobs": [],
            "created_at": now,
            "updated_at": now,
        }
        self.work_sets[work_set_id] = record
        if idempotency_key:
            self._ws_idempotency[("default", idempotency_key)] = work_set_id
        return dict(record)

    def get_work_set(
        self, work_set_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None:
        del correlation_id
        item = self.work_sets.get(work_set_id)
        return dict(item) if item else None

    def get_assignment(
        self, assignment_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None:
        del correlation_id
        item = self.assignments.get(assignment_id)
        return dict(item) if item else None

    def create_job(
        self,
        payload: dict[str, Any],
        *,
        idempotency_key: str = "",
        correlation_id: str = "",
    ) -> dict[str, Any]:
        del correlation_id
        if idempotency_key:
            existing_id = self._job_idempotency.get(("default", idempotency_key))
            if existing_id and existing_id in self.jobs:
                return dict(self.jobs[existing_id])
        job_id = f"job-{uuid4().hex[:12]}"
        now = self._now()
        record = dict(payload)
        record.update(
            {
                "id": job_id,
                "tenant_id": str(payload.get("tenant_id") or "default"),
                "state": str(payload.get("state") or "DISPATCHED"),
                "idempotency_key": idempotency_key,
                "created_at": now,
                "updated_at": now,
            }
        )
        self.jobs[job_id] = record
        if idempotency_key:
            self._job_idempotency[("default", idempotency_key)] = job_id
        return dict(record)

    def get_job(
        self, job_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any] | None:
        del correlation_id
        item = self.jobs.get(job_id)
        return dict(item) if item else None

    def cancel_job(
        self, job_id: str, *, correlation_id: str = ""
    ) -> dict[str, Any]:
        del correlation_id
        item = self.jobs.get(job_id)
        if item is None:
            raise FleetError(f"job not found: {job_id}")
        now = self._now()
        updated = {**item, "state": "CANCEL_REQUESTED", "updated_at": now}
        self.jobs[job_id] = updated
        return dict(updated)
