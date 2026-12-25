# Copyright (C) 2026 NereidAI
# SPDX-License-Identifier: Apache-2.0
"""Explicit migration runner: ``python -m nereidpilot.migrate up|down``.

Applies numbered ``migrations/*.up.sql`` scripts and tracks applied
versions in ``schema_migrations``. Never invoked from application
startup (treaty §9); the operator provisions the database first.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import psycopg

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"


def _connect() -> psycopg.Connection:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL is not set; refusing to migrate")
    return psycopg.connect(url, autocommit=True)


def _ensure_table(conn: psycopg.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    )


def _applied(conn: psycopg.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT version FROM schema_migrations").fetchall()}


def up() -> None:
    """Apply every pending ``*.up.sql`` migration, in order."""
    with _connect() as conn:
        _ensure_table(conn)
        done = _applied(conn)
        for script in sorted(MIGRATIONS_DIR.glob("*.up.sql")):
            version = script.name.removesuffix(".up.sql")
            if version in done:
                continue
            conn.execute(script.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (version,))
            print(f"applied {version}")


def down() -> None:
    """Roll back the latest applied migration via its ``*.down.sql``."""
    with _connect() as conn:
        _ensure_table(conn)
        rows = conn.execute(
            "SELECT version FROM schema_migrations ORDER BY applied_at DESC LIMIT 1"
        ).fetchall()
        if not rows:
            print("nothing to roll back")
            return
        version = rows[0][0]
        script = MIGRATIONS_DIR / f"{version}.down.sql"
        if not script.exists():
            raise SystemExit(f"no down script for {version}")
        conn.execute(script.read_text(encoding="utf-8"))
        conn.execute("DELETE FROM schema_migrations WHERE version = %s", (version,))
        print(f"rolled back {version}")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("up", "down"):
        raise SystemExit("usage: python -m nereidpilot.migrate up|down")
    (up if sys.argv[1] == "up" else down)()
