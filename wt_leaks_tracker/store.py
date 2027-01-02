"""High-level database access used by the interface."""
from __future__ import annotations

import base64
import json
import shutil
import uuid
from pathlib import Path

from .config import CATEGORIES, DATA_DIR, IMG_DIR, NATIONS, UNKNOWN_NATION
from .db import _confirmed_key, _remember_confirmed, _set_status, connect, get_setting, log_event
from .feed import export_feed
from .i18n import tr
from .matching import norm_name
from .sync import match_manual
from .util import now

def nation_key(n: str):
    if n in NATIONS:
        return (0, NATIONS.index(n), "")
    return (2, 0, n) if n == UNKNOWN_NATION else (1, 0, n.lower())


def category_key(c: str):
    return CATEGORIES.index(c) if c in CATEGORIES else len(CATEGORIES)


class Store:
    def __init__(self, path: Path | None = None):
        self.conn = connect(path)

    def vehicles(self):
        return [dict(r) for r in self.conn.execute("SELECT * FROM vehicles")]

    def vehicle(self, vid: int):
        r = self.conn.execute("SELECT * FROM vehicles WHERE id=?", (vid,)).fetchone()
        return dict(r) if r else None

    def images(self, vid: int):
        return [dict(r) for r in self.conn.execute("SELECT * FROM images WHERE vehicle_id=? ORDER BY id", (vid,))]

    def thumbnails(self) -> dict[int, str]:
        """First screenshot still on disk, for every entry that has one."""
        found: dict[int, str] = {}
        for r in self.conn.execute("SELECT vehicle_id, path FROM images ORDER BY id"):
            if r["vehicle_id"] not in found and Path(r["path"]).is_file():
                found[r["vehicle_id"]] = r["path"]
        return found

    def last_updates(self) -> dict[int, str]:
        """Timestamp of the latest history event of every entry."""
        return {r["vehicle_id"]: r["ts"] for r in self.conn.execute(
            "SELECT vehicle_id, MAX(ts) AS ts FROM events GROUP BY vehicle_id")}

    def events(self, vid: int):
        return [dict(r) for r in self.conn.execute("SELECT * FROM events WHERE vehicle_id=? ORDER BY id DESC", (vid,))]

    def last_sync(self) -> str:
        r = self.conn.execute("SELECT value FROM meta WHERE key='last_sync'").fetchone()
        return r["value"] if r else ""

    def get_setting(self, key: str, default: str = "") -> str:
        return get_setting(self.conn, key, default)

    def export_feed(self, dest: Path) -> int:
        return export_feed(self.conn, dest)

    def set_setting(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES (?,?)", ("setting." + key, value))

    def add_manual(self, name: str, nation: str, category: str, note: str, images: list[Path],
                   event: str = "manual_added") -> int:
        ts = now()
        with self.conn:
            cur = self.conn.execute(
                """INSERT INTO vehicles(name,name_norm,nation,category,source,status,note,first_seen_date,
                   tracked_at,status_changed_at) VALUES (?,?,?,?, 'manual','unused',?,?,?,?)""",
                (name, norm_name(name), nation, category, note, ts[:10], ts, ts),
            )
            assert cur.lastrowid is not None
            vid = cur.lastrowid
            log_event(self.conn, vid, event, ts)
            match_manual(self.conn, ts)   # peut déjà correspondre à un ajout connu
        self.add_images(vid, images)
        return vid

    def update(self, vid: int, name: str, nation: str, category: str, note: str) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE vehicles SET name=?, name_norm=?, nation=?, category=?, note=?, user_edited=1 WHERE id=?",
                (name, norm_name(name), nation, category, note, vid),
            )
            log_event(self.conn, vid, "edited")

    def delete(self, vid: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM vehicles WHERE id=?", (vid,))
        shutil.rmtree(IMG_DIR / str(vid), ignore_errors=True)

    def mark_in_game(self, vid: int, version: str) -> None:
        with self.conn:
            if version:
                _set_status(self.conn, vid, "added_to_game", "marked_v", version, ver=version)
            else:
                _set_status(self.conn, vid, "added_to_game", "marked")

    def api_review(self, vid: int):
        row = self.conn.execute(
            """SELECT r.*, a.country, a.vehicle_type FROM api_match_reviews r
               LEFT JOIN wt_api_vehicles a ON a.identifier=r.identifier
               WHERE r.vehicle_id=? ORDER BY r.detected_at DESC, r.id DESC LIMIT 1""", (vid,)
        ).fetchone()
        return dict(row) if row else None

    def decide_api_review(self, vid: int, accept: bool) -> None:
        with self.conn:
            row = self.conn.execute(
                "SELECT * FROM api_match_reviews WHERE vehicle_id=? AND decision='pending' ORDER BY detected_at DESC, id DESC LIMIT 1",
                (vid,),
            ).fetchone()
            if not row:
                return
            if accept:
                vehicle = self.vehicle(vid)
                self.conn.execute(
                    "UPDATE api_match_reviews SET previous_status=?, previous_release_version=? WHERE id=?",
                    (vehicle["status"], vehicle["release_version"], row["id"]),
                )
                _set_status(self.conn, vid, "added_to_game", "api_in_game", row["version"],
                            identifier=row["identifier"])
                if vehicle["uid"]:
                    _remember_confirmed(self.conn, vehicle["source"], vehicle["uid"])
                decision = "confirmed"
            else:
                log_event(self.conn, vid, "api_match_rejected", identifier=row["identifier"])
                decision = "rejected"
            self.conn.execute("UPDATE api_match_reviews SET decision=? WHERE id=?", (decision, row["id"]))

    def undo_api_review(self, vid: int) -> bool:
        with self.conn:
            row = self.conn.execute(
                """SELECT * FROM api_match_reviews WHERE vehicle_id=? AND decision IN ('confirmed','rejected')
                   ORDER BY detected_at DESC, id DESC LIMIT 1""", (vid,)
            ).fetchone()
            if not row:
                return False
            vehicle = self.vehicle(vid)
            if row["decision"] == "confirmed":
                previous_status = row["previous_status"]
                has_snapshot = bool(previous_status)
                previous_version = row["previous_release_version"]
                if not has_snapshot:
                    for event in self.conn.execute(
                        "SELECT text FROM events WHERE vehicle_id=? ORDER BY id DESC", (vid,)
                    ):
                        try:
                            data = json.loads(event["text"])
                        except (TypeError, ValueError):
                            continue
                        args = data.get("a", {})
                        if data.get("k") == "api_in_game" and args.get("identifier") == row["identifier"]:
                            previous_status = args.get("previous_status") or "unused"
                            break
                previous_status = previous_status or "unused"
                if has_snapshot:
                    self.conn.execute(
                        "UPDATE vehicles SET status=?, status_changed_at=?, release_version=? WHERE id=?",
                        (previous_status, now(), previous_version, vid),
                    )
                else:
                    self.conn.execute(
                        "UPDATE vehicles SET status=?, status_changed_at=? WHERE id=?",
                        (previous_status, now(), vid),
                    )
                log_event(self.conn, vid, "api_review_undone", identifier=row["identifier"],
                          restored_status=previous_status)
                if vehicle["uid"]:
                    self.conn.execute("DELETE FROM meta WHERE key=?", (_confirmed_key(vehicle["source"], vehicle["uid"]),))
            else:
                log_event(self.conn, vid, "api_review_undone", identifier=row["identifier"],
                          restored_status=vehicle["status"])
            self.conn.execute(
                "UPDATE api_match_reviews SET decision='pending', previous_status='', previous_release_version='' WHERE id=?",
                (row["id"],),
            )
            return True

    def add_images(self, vid: int, paths: list[Path]) -> None:
        if not paths:
            return
        dest = IMG_DIR / str(vid)
        dest.mkdir(parents=True, exist_ok=True)
        with self.conn:
            for p in paths:
                p = Path(p)
                target = dest / f"{uuid.uuid4().hex[:8]}_{p.name}"
                shutil.copy2(p, target)
                self.conn.execute("INSERT INTO images(vehicle_id, path) VALUES (?,?)", (vid, str(target)))
            log_event(self.conn, vid, "shots", n=len(paths))

    def import_leaks(self, path: Path) -> tuple[int, int]:
        """Import a wt-leeks JSON file. Returns (added, skipped_duplicates).

        {"format": "wt-leeks-import", "version": 1, "leaks": [
            {"name": "...", "nation": "USA", "category": "Ground", "note": "...", "source_url": "...",
             "status": "unused" | "added_to_game", "version": "2.61.0.42",
             "images": [{"filename": "shot.png", "data_b64": "..."}  |  "relative/path.png"]}]}
        """
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("format") != "wt-leeks-import":
            raise ValueError(tr("import.bad"))
        leaks = data.get("leaks", [])
        if not isinstance(leaks, list):
            raise ValueError(tr("import.bad"))
        nations = {n.lower(): n for n in NATIONS + [UNKNOWN_NATION]}
        cats = {c.lower(): c for c in CATEGORIES}
        valid_statuses = {"unused", "added_to_game", "leaked", "removed_from_files"}
        tmp = DATA_DIR / "tmp" / "import"
        tmp.mkdir(parents=True, exist_ok=True)
        added = skipped = 0
        try:
            for it in leaks:
                if not isinstance(it, dict):
                    continue
                name = str(it.get("name", "")).strip()
                if not name:
                    continue
                nation = nations.get(str(it.get("nation", "")).strip().lower(), UNKNOWN_NATION)
                cat = cats.get(str(it.get("category", "")).strip().lower(), "Other")
                status = str(it.get("status", "")).strip().lower()
                if status and status not in valid_statuses:
                    status = "unused"
                note = " ".join(x for x in (str(it.get("note", "")).strip(), str(it.get("source_url", "")).strip()) if x)
                if self.conn.execute(
                    "SELECT 1 FROM vehicles WHERE source='manual' AND name_norm=? AND category=? AND nation=?",
                    (norm_name(name), cat, nation),
                ).fetchone():
                    skipped += 1
                    continue
                files: list[Path] = []
                images = it.get("images", [])
                if not isinstance(images, list):
                    images = []
                for im in images:
                    try:
                        if isinstance(im, dict):
                            fn = Path(str(im.get("filename", "shot.png"))).name
                            if Path(fn).suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                                fn += ".png"
                            target = tmp / f"{uuid.uuid4().hex[:8]}_{fn}"
                            target.write_bytes(base64.b64decode(im["data_b64"]))
                            files.append(target)
                        elif (path.parent / str(im)).is_file():
                            files.append(path.parent / str(im))
                    except (KeyError, ValueError, OSError):
                        continue
                vid = self.add_manual(name, nation, cat, note, files, event="imported")
                if status == "added_to_game":
                    version = str(it.get("version", "")).strip()
                    with self.conn:
                        if version:
                            _set_status(self.conn, vid, "added_to_game", "marked_v", version, ver=version)
                        else:
                            _set_status(self.conn, vid, "added_to_game", "marked")
                added += 1
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return added, skipped

    def remove_image(self, image_id: int) -> None:
        r = self.conn.execute("SELECT vehicle_id, path FROM images WHERE id=?", (image_id,)).fetchone()
        if not r:
            return
        Path(r["path"]).unlink(missing_ok=True)
        with self.conn:
            self.conn.execute("DELETE FROM images WHERE id=?", (image_id,))
            log_event(self.conn, r["vehicle_id"], "shot_removed")

