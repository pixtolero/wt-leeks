"""Database schema migrations.

Each migration is a (version, function) tuple. Migrations are applied in order
on connect() and tracked in the meta table with key 'migration.<version>'.
"""
from __future__ import annotations

import sqlite3
from typing import Callable

from .util import now


def _migration_001_add_previous_status(conn: sqlite3.Connection) -> None:
    """Add previous_status column to api_match_reviews."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(api_match_reviews)")}
    if "previous_status" not in cols:
        conn.execute("ALTER TABLE api_match_reviews ADD COLUMN previous_status TEXT NOT NULL DEFAULT ''")


def _migration_002_add_previous_release_version(conn: sqlite3.Connection) -> None:
    """Add previous_release_version column to api_match_reviews."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(api_match_reviews)")}
    if "previous_release_version" not in cols:
        conn.execute(
            "ALTER TABLE api_match_reviews ADD COLUMN previous_release_version TEXT NOT NULL DEFAULT ''"
        )


def _migration_003_add_image_path(conn: sqlite3.Connection) -> None:
    """Add image_path column to vehicles."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(vehicles)")}
    if "image_path" not in cols:
        conn.execute("ALTER TABLE vehicles ADD COLUMN image_path TEXT NOT NULL DEFAULT ''")


def _migration_004_add_indexes(conn: sqlite3.Connection) -> None:
    """Add indexes on frequently queried columns for better query performance."""
    conn.execute("CREATE INDEX IF NOT EXISTS idx_vehicles_source ON vehicles(source)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_vehicles_status ON vehicles(status)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_vehicles_source_status ON vehicles(source, status)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_api_reviews_decision ON api_match_reviews(decision)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_events_vehicle ON events(vehicle_id)")


MIGRATIONS: list[tuple[int, Callable[[sqlite3.Connection], None]]] = [
    (1, _migration_001_add_previous_status),
    (2, _migration_002_add_previous_release_version),
    (3, _migration_003_add_image_path),
    (4, _migration_004_add_indexes),
]


def apply_migrations(conn: sqlite3.Connection) -> None:
    """Apply all pending migrations in version order."""
    rows = conn.execute("SELECT key FROM meta WHERE key LIKE 'migration.%'").fetchall()
    applied_versions = {int(r[0].split(".")[-1]) for r in rows}

    with conn:
        for version, migration in MIGRATIONS:
            if version in applied_versions:
                continue
            migration(conn)
            conn.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)",
                (f"migration.{version}", now()),
            )
