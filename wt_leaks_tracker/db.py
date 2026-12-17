"""SQLite schema, connection and low-level helpers."""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from .config import CATEGORIES, DB_PATH, STATUS_CLASS, UNKNOWN_NATION
from .matching import norm_name
from .util import now

SCHEMA = """
CREATE TABLE IF NOT EXISTS vehicles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_norm TEXT NOT NULL,
    uid TEXT,
    nation TEXT NOT NULL DEFAULT 'Unknown',
    category TEXT NOT NULL,
    source TEXT NOT NULL,                 -- gszabi99 | manual
    origin TEXT NOT NULL DEFAULT '',      -- unused | leaked (gszabi99 uniquement)
    status TEXT NOT NULL DEFAULT 'unused',-- unused | added_to_game | removed_from_files
    note TEXT NOT NULL DEFAULT '',
    release_version TEXT NOT NULL DEFAULT '',
    first_seen_date TEXT NOT NULL DEFAULT '',
    first_seen_version TEXT NOT NULL DEFAULT '',
    image_url TEXT NOT NULL DEFAULT '',
    image_path TEXT NOT NULL DEFAULT '',   -- local copy, kept even if the site drops the entry
    user_edited INTEGER NOT NULL DEFAULT 0,
    tracked_at TEXT NOT NULL,
    status_changed_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_vehicle_uid ON vehicles(source, uid) WHERE uid IS NOT NULL;
CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    path TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    ts TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS game_additions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    name_norm TEXT NOT NULL,
    uid TEXT NOT NULL,
    category TEXT NOT NULL,
    nation TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '',
    date TEXT NOT NULL,
    UNIQUE(uid, date)
);
CREATE TABLE IF NOT EXISTS wt_api_vehicles (
    identifier TEXT PRIMARY KEY,
    country TEXT NOT NULL DEFAULT '',
    vehicle_type TEXT NOT NULL DEFAULT '',
    first_seen TEXT NOT NULL,
    baseline INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS api_match_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    identifier TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '',
    detected_at TEXT NOT NULL,
    decision TEXT NOT NULL DEFAULT 'pending',
    previous_status TEXT NOT NULL DEFAULT '',
    previous_release_version TEXT NOT NULL DEFAULT '',
    UNIQUE(vehicle_id, identifier)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


VEHICLE_COLS = {
    "id", "name", "name_norm", "uid", "nation", "category", "source", "origin", "status", "note",
    "release_version", "first_seen_date", "first_seen_version", "image_url", "user_edited",
    "tracked_at", "status_changed_at",
}


def _backup_legacy_db(path: Path):
    """A leaks.db written by an older version has a different schema: back it up and return
    its manual leaks (and their screenshots) so they can be restored into the new database."""
    if not path.exists():
        return None
    old = sqlite3.connect(path)
    old.row_factory = sqlite3.Row
    try:
        cols = {r[1] for r in old.execute("PRAGMA table_info(vehicles)")}
        if not cols or VEHICLE_COLS <= cols:
            return None            # empty database or already up to date
        manual: list[dict] = []
        shots: dict[int, list[str]] = {}
        try:
            if "source" in cols:
                manual = [dict(r) for r in old.execute("SELECT * FROM vehicles WHERE source='manual'")]
            for r in old.execute("SELECT * FROM images"):
                r = dict(r)
                shots.setdefault(int(r.get("vehicle_id") or 0), []).append(r.get("path") or r.get("file") or "")
        except sqlite3.Error:
            pass
    finally:
        old.close()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for suffix in ("", "-wal", "-shm"):
        f = path.with_name(path.name + suffix)
        if f.exists():
            f.rename(path.with_name(f"{path.name}.bak-{stamp}{suffix}"))
    print(f"Old database backed up as {path.name}.bak-{stamp}", file=sys.stderr)
    return manual, shots


def _restore_legacy(conn: sqlite3.Connection, legacy) -> None:
    manual, shots = legacy
    ts = now()
    with conn:
        for r in manual:
            name = str(r.get("name") or "").strip()
            if not name:
                continue
            cat = r.get("category") if r.get("category") in CATEGORIES else "Other"
            status = r.get("status") if r.get("status") in STATUS_CLASS else "unused"
            nation = str(r.get("nation") or UNKNOWN_NATION)
            cur = conn.execute(
                """INSERT INTO vehicles(name,name_norm,nation,category,source,status,note,release_version,
                   first_seen_date,tracked_at,status_changed_at) VALUES (?,?,?,?, 'manual',?,?,?,?,?,?)""",
                (name, norm_name(name), nation, cat, status, str(r.get("note") or ""),
                 str(r.get("release_version") or ""), ts[:10], ts, ts),
            )
            assert cur.lastrowid is not None
            log_event(conn, cur.lastrowid, "restored", ts)
            for p in shots.get(r.get("id"), []):
                if p and Path(p).is_file():
                    conn.execute("INSERT INTO images(vehicle_id, path) VALUES (?,?)", (cur.lastrowid, p))


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    legacy = _backup_legacy_db(path)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    review_cols = {r[1] for r in conn.execute("PRAGMA table_info(api_match_reviews)")}
    if "previous_status" not in review_cols:
        conn.execute("ALTER TABLE api_match_reviews ADD COLUMN previous_status TEXT NOT NULL DEFAULT ''")
    if "previous_release_version" not in review_cols:
        conn.execute("ALTER TABLE api_match_reviews ADD COLUMN previous_release_version TEXT NOT NULL DEFAULT ''")
    if "image_path" not in {r[1] for r in conn.execute("PRAGMA table_info(vehicles)")}:
        conn.execute("ALTER TABLE vehicles ADD COLUMN image_path TEXT NOT NULL DEFAULT ''")
    if legacy:
        _restore_legacy(conn, legacy)
    _restore_confirmed(conn)
    return conn


def _confirmed_key(source: str, uid: str) -> str:
    return f"confirmed.{source}|{uid}"


def is_confirmed_in_game(conn, source: str, uid: str) -> bool:
    """True if the user confirmed an API match for this synced entry."""
    return conn.execute("SELECT 1 FROM meta WHERE key=?", (_confirmed_key(source, uid),)).fetchone() is not None


def _remember_confirmed(conn, source: str, uid: str) -> None:
    conn.execute("INSERT OR IGNORE INTO meta(key,value) VALUES (?,?)", (_confirmed_key(source, uid), now()))


def _restore_confirmed(conn) -> None:
    """Backfill matches confirmed by older versions, which a later sync could revert."""
    rows = conn.execute(
        """SELECT v.id, v.source, v.uid, v.status, r.identifier, r.version FROM api_match_reviews r
           JOIN vehicles v ON v.id=r.vehicle_id WHERE r.decision='confirmed' AND v.uid IS NOT NULL""").fetchall()
    with conn:
        for r in rows:
            if is_confirmed_in_game(conn, r["source"], r["uid"]):
                continue
            _remember_confirmed(conn, r["source"], r["uid"])
            if r["status"] != "added_to_game":
                _set_status(conn, r["id"], "added_to_game", "api_in_game", r["version"], identifier=r["identifier"])


def log_event(conn, vid: int, key: str, ts: str | None = None, **kw) -> None:
    conn.execute("INSERT INTO events(vehicle_id, ts, text) VALUES (?,?,?)",
                 (vid, ts or now(), json.dumps({"k": key, "a": kw}, ensure_ascii=False)))


def _set_status(conn, vid: int, status: str, key: str, version: str = "", ts: str | None = None, **kw) -> None:
    ts = ts or now()
    row = conn.execute("SELECT status FROM vehicles WHERE id=?", (vid,)).fetchone()
    previous = row["status"] if row else "unknown"
    conn.execute(
        "UPDATE vehicles SET status=?, status_changed_at=?, release_version=CASE WHEN ?<>'' THEN ? ELSE release_version END WHERE id=?",
        (status, ts, version, version, vid),
    )
    log_event(conn, vid, key, ts, previous_status=previous, new_status=status, version=version, **kw)



def get_setting(conn, key: str, default: str = "") -> str:
    r = conn.execute("SELECT value FROM meta WHERE key=?", ("setting." + key,)).fetchone()
    return r["value"] if r else default

