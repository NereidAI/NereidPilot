# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""PostgreSQL persistence for Plans and audit records.

Production runs on PostgreSQL (CloudNativePG in the cluster);
``DATABASE_URL`` is the only connection fact. The in-memory store is
kept for tests and local runs without a database. Writes are
transactional per Plan: plan row + audit row commit together.
"""

from __future__ import annotations

import json
from typing import Protocol

import psycopg

from .audit import AuditRecord
from .auth import Identity
from .plan import Plan


class PlanStore(Protocol):
    """Persistence boundary for Plans and their audit trail."""

    def save_plan(self, plan: Plan, intent: str, dispatched: bool) -> None: ...
    def save_audit(self, record: AuditRecord) -> None: ...
    def list_audit(self) -> list[AuditRecord]: ...
    def get_plan(self, plan_id: str) -> dict[str, object] | None: ...
    def upsert_user(self, identity: Identity) -> None: ...
    def dashboard_stats(self) -> dict[str, object]: ...
    def get_settings(self, sub: str) -> dict[str, object]: ...
    def save_settings(self, sub: str, settings: dict[str, object]) -> None: ...
    def update_profile(self, sub: str, name: str | None, username: str | None) -> None: ...


class PostgresStore:
    """PostgreSQL-backed store; requires migrations applied first."""

    def __init__(self, database_url: str) -> None:
        self._conn = psycopg.connect(database_url, autocommit=False)

    def save_plan(self, plan: Plan, intent: str, dispatched: bool) -> None:
        """Insert the Plan payload; fails if the plan_id already exists."""
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO plans (plan_id, intent, payload, sage_result, dispatched) "
                "VALUES (%s, %s, %s, %s, %s)",
                (
                    plan.plan_id,
                    intent,
                    json.dumps(plan.model_dump(exclude_none=True)),
                    str(plan.sage_evaluation["result"]),
                    dispatched,
                ),
            )
        self._conn.commit()

    def save_audit(self, record: AuditRecord) -> None:
        """Append one audit record (contract §6 fields)."""
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO audit_records (plan_id, decision_id, decision_version, "
                "device_id, confirmation_token_present, result, timestamp) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    record.plan_id,
                    record.decision_id,
                    record.decision_version,
                    record.device_id,
                    record.confirmation_token_present,
                    record.result,
                    record.timestamp,
                ),
            )
        self._conn.commit()

    def get_plan(self, plan_id: str) -> dict[str, object] | None:
        """Return the stored Plan payload plus intent and dispatch flag."""
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT payload, intent, sage_result, dispatched "
                "FROM plans WHERE plan_id = %s",
                (plan_id,),
            )
            row = cur.fetchone()
            if not row:
                return None
            return {
                "plan": row[0],
                "intent": row[1],
                "sage_result": row[2],
                "dispatched": row[3],
            }

    def list_audit(self) -> list[AuditRecord]:
        """Return audit records, newest first."""
        with self._conn.cursor() as cur:
            cur.execute(
                "SELECT plan_id, decision_id, decision_version, device_id, "
                "confirmation_token_present, result, timestamp "
                "FROM audit_records ORDER BY id DESC"
            )
            return [
                AuditRecord(
                    plan_id=row[0],
                    decision_id=row[1],
                    decision_version=row[2],
                    device_id=row[3],
                    confirmation_token_present=row[4],
                    result=row[5],
                    timestamp=str(row[6]),
                )
                for row in cur.fetchall()
            ]

    def dashboard_stats(self) -> dict[str, object]:
        """Aggregate counts for the dashboard (plans, verdicts, dispatch)."""
        with self._conn.cursor() as cur:
            cur.execute("SELECT count(*) FROM plans")
            total = int(cur.fetchone()[0])  # type: ignore[index]
            cur.execute("SELECT count(*) FROM plans WHERE dispatched")
            dispatched = int(cur.fetchone()[0])  # type: ignore[index]
            cur.execute("SELECT count(*) FROM audit_records")
            audits = int(cur.fetchone()[0])  # type: ignore[index]
            cur.execute(
                "SELECT sage_result, count(*) FROM plans GROUP BY sage_result ORDER BY sage_result"
            )
            verdicts = {row[0]: row[1] for row in cur.fetchall()}
        return {
            "total_plans": total,
            "dispatched": dispatched,
            "audit_records": audits,
            "verdicts": verdicts,
        }

    def upsert_user(self, identity: Identity) -> None:
        """JIT-provision/update the local user keyed by ``sub``."""
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO local_users (sub, email, preferred_username, name, roles, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, now()) "
                "ON CONFLICT (sub) DO UPDATE SET email = EXCLUDED.email, "
                "preferred_username = EXCLUDED.preferred_username, name = EXCLUDED.name, "
                "roles = EXCLUDED.roles, updated_at = now()",
                (
                    identity.sub,
                    identity.email,
                    identity.preferred_username,
                    identity.name,
                    json.dumps(identity.roles),
                ),
            )
        self._conn.commit()

    def get_settings(self, sub: str) -> dict[str, object]:
        """Return stored settings for a user (empty dict if unset)."""
        with self._conn.cursor() as cur:
            cur.execute("SELECT settings FROM user_settings WHERE sub = %s", (sub,))
            row = cur.fetchone()
            return dict(row[0]) if row else {}

    def save_settings(self, sub: str, settings: dict[str, object]) -> None:
        """Persist (replace) the user's settings JSON."""
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO user_settings (sub, settings, updated_at) VALUES (%s, %s, now()) "
                "ON CONFLICT (sub) DO UPDATE SET settings = EXCLUDED.settings, updated_at = now()",
                (sub, json.dumps(settings)),
            )
        self._conn.commit()

    def update_profile(self, sub: str, name: str | None, username: str | None) -> None:
        """Edit local user name/username (email and roles stay server-owned)."""
        with self._conn.cursor() as cur:
            cur.execute(
                "UPDATE local_users SET name = %s, preferred_username = %s, updated_at = now() "
                "WHERE sub = %s",
                (name, username, sub),
            )
        self._conn.commit()

    def close(self) -> None:
        """Close the underlying connection."""
        self._conn.close()


class MemoryStore:
    """In-memory store for tests and runs without DATABASE_URL."""

    def __init__(self) -> None:
        self.plans: dict[str, Plan] = {}
        self.intents: dict[str, str] = {}
        self.records: list[AuditRecord] = []
        self.users: dict[str, Identity] = {}
        self.settings: dict[str, dict[str, object]] = {}

    def upsert_user(self, identity: Identity) -> None:
        self.users[identity.sub] = identity

    def get_settings(self, sub: str) -> dict[str, object]:
        return dict(self.settings.get(sub, {}))

    def save_settings(self, sub: str, settings: dict[str, object]) -> None:
        self.settings[sub] = dict(settings)

    def update_profile(self, sub: str, name: str | None, username: str | None) -> None:
        user = self.users.get(sub)
        if user is not None:
            self.users[sub] = Identity(
                sub=user.sub,
                email=user.email,
                name=name,
                preferred_username=username,
                roles=user.roles,
            )

    def dashboard_stats(self) -> dict[str, object]:
        verdicts: dict[str, int] = {}
        for plan in self.plans.values():
            result = str(plan.sage_evaluation["result"])
            verdicts[result] = verdicts.get(result, 0) + 1
        return {
            "total_plans": len(self.plans),
            "dispatched": sum(1 for p in self.plans.values() if p.sage_evaluation["result"] == "allow"),
            "audit_records": len(self.records),
            "verdicts": verdicts,
        }

    def save_plan(self, plan: Plan, intent: str, dispatched: bool) -> None:
        self.plans[plan.plan_id] = plan
        self.intents[plan.plan_id] = intent

    def save_audit(self, record: AuditRecord) -> None:
        self.records.append(record)

    def list_audit(self) -> list[AuditRecord]:
        return list(reversed(self.records))

    def get_plan(self, plan_id: str) -> dict[str, object] | None:
        plan = self.plans.get(plan_id)
        if plan is None:
            return None
        return {
            "plan": plan.model_dump(exclude_none=True),
            "intent": self.intents.get(plan_id, ""),
            "sage_result": str(plan.sage_evaluation["result"]),
            "dispatched": plan.sage_evaluation["result"] == "allow",
        }
