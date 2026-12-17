"""Community feed: fetch, apply to the database, export; and retention helpers."""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

from .config import CATEGORIES, FEED_FORMAT, FEED_KEEP_DAYS, IMG_DIR, NATIONS, UNKNOWN_NATION
from .db import _set_status, is_confirmed_in_game, log_event
from .http import get_cached
from .images import download_image
from .matching import category_group, load_overrides, norm_name
from .util import now

def feed_id(name: str, category: str, nation: str) -> str:
    return hashlib.sha1(f"{norm_name(name)}|{category_group(category)}|{nation}".encode()).hexdigest()[:12]


def _join(base: str, ref: str) -> str:
    if ref.startswith("http"):
        return ref
    if base.startswith("http"):
        return urllib.parse.urljoin(base, ref)
    return str(Path(base).parent / ref)       # local feed file


def fetch_feed(url: str) -> dict:
    if url.startswith("http"):
        key = "feed-" + hashlib.sha1(url.encode()).hexdigest()[:12]
        data = json.loads(get_cached(key, url, timeout=30, max_bytes=5_000_000)[0])
    else:
        data = json.loads(Path(url).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != FEED_FORMAT:
        raise ValueError("not a wt-leeks feed")
    return data


def _norm_nation(n) -> str:
    return {x.lower(): x for x in NATIONS + [UNKNOWN_NATION]}.get(str(n or "").strip().lower(), str(n or "").strip() or UNKNOWN_NATION)


def _norm_cat(c) -> str:
    return {x.lower(): x for x in CATEGORIES}.get(str(c or "").strip().lower(), "Other")


def apply_feed(conn: sqlite3.Connection, feed: dict, url: str, ts: str | None = None) -> dict:
    """Merge the maintainer's feed into the database (source='community')."""
    ts = ts or now()
    cnt = dict(feed_new=0, feed_changed=0, feed_removed=0)
    leaks = [l for l in feed.get("leaks", []) if isinstance(l, dict) and str(l.get("name", "")).strip() and l.get("id")]
    manual_ids = {feed_id(r["name"], r["category"], r["nation"]): r["id"]
                  for r in conn.execute("SELECT id, name, category, nation FROM vehicles WHERE source='manual'")}
    prev = {r["uid"]: r for r in conn.execute("SELECT * FROM vehicles WHERE source='community'")}
    seen = set()
    with conn:
        for l in leaks:
            uid = "feed:" + str(l["id"])
            name = str(l["name"]).strip()
            nation, cat = _norm_nation(l.get("nation")), _norm_cat(l.get("category"))
            status = "added_to_game" if l.get("status") == "added_to_game" else "leaked"
            if str(l["id"]) in manual_ids:        # maintainer's own manual entry: no duplicate,
                vid = manual_ids[str(l["id"])]    # but its status still follows the feed
                seen.add(uid)                     # a community row sharing this id must not be archived
                if status == "added_to_game":
                    row = conn.execute("SELECT status FROM vehicles WHERE id=?", (vid,)).fetchone()
                    if row and row["status"] in ("unused", "leaked"):
                        _set_status(conn, vid, "added_to_game", "feed_in_game", str(l.get("version", "")), ts)
                        cnt["feed_changed"] += 1
                continue
            seen.add(uid)
            imgs = [_join(url, str(i)) for i in (l.get("images") or []) if i]
            main_img = imgs[0] if imgs else ""
            row = prev.get(uid)
            if row is None:
                if status == "added_to_game" or is_confirmed_in_game(conn, "community", uid):
                    continue                      # never resurrect something already in the game
                cur = conn.execute(
                    """INSERT INTO vehicles(name,name_norm,uid,nation,category,source,origin,status,note,
                       first_seen_date,image_url,tracked_at,status_changed_at)
                       VALUES (?,?,?,?,?,'community','',?,?,?,?,?,?)""",
                    (name, norm_name(name), uid, nation, cat, status, str(l.get("note", "")),
                     str(l.get("added") or ts[:10]), main_img, ts, ts))
                assert cur.lastrowid is not None
                log_event(conn, cur.lastrowid, "feed_added", ts)
                cnt["feed_new"] += 1
                continue
            if not row["user_edited"]:
                conn.execute("UPDATE vehicles SET name=?, name_norm=?, nation=?, category=?, note=?, image_url=? WHERE id=?",
                             (name, norm_name(name), nation, cat, str(l.get("note", "")), main_img or row["image_url"], row["id"]))
            if status == "added_to_game" and row["status"] in ("unused", "leaked"):
                _set_status(conn, row["id"], "added_to_game", "feed_in_game", str(l.get("version", "")), ts)
                cnt["feed_changed"] += 1
            elif status == "leaked" and row["status"] == "unused":
                _set_status(conn, row["id"], "leaked", "feed_leaked", ts=ts)
                cnt["feed_changed"] += 1
            elif status == "leaked" and row["status"] == "removed_from_files":
                _set_status(conn, row["id"], "leaked", "feed_restored", ts=ts)
                cnt["feed_changed"] += 1
        if leaks or not any(r["status"] in ("unused", "leaked") for r in prev.values()):
            for uid, row in prev.items():         # dropped from the feed -> purged with its files
                if uid not in seen and row["status"] in ("unused", "leaked", "removed_from_files"):
                    vid = row["id"]
                    with conn:
                        conn.execute("DELETE FROM images WHERE vehicle_id=?", (vid,))
                        conn.execute("DELETE FROM vehicles WHERE id=?", (vid,))
                    shutil.rmtree(IMG_DIR / str(vid), ignore_errors=True)
                    p = row["image_path"]
                    if p and not conn.execute("SELECT 1 FROM vehicles WHERE image_path=?", (p,)).fetchone() \
                            and not conn.execute("SELECT 1 FROM images WHERE path=?", (p,)).fetchone():
                        Path(p).unlink(missing_ok=True)
                    cnt["feed_removed"] += 1
    # extra screenshots (the first image is the main one, handled by cache_images)
    by_uid = {r["uid"]: r["id"] for r in conn.execute("SELECT id, uid FROM vehicles WHERE source='community'")}
    for l in leaks:
        vid = by_uid.get("feed:" + str(l["id"]))
        extra = [_join(url, str(i)) for i in (l.get("images") or [])][1:]
        for u in extra:
            p = download_image(u) if vid else None
            if p and not conn.execute("SELECT 1 FROM images WHERE vehicle_id=? AND path=?", (vid, str(p))).fetchone():
                with conn:
                    conn.execute("INSERT INTO images(vehicle_id, path) VALUES (?,?)", (vid, str(p)))
    return cnt


def export_feed(conn: sqlite3.Connection, dest: Path) -> int:
    """Write dest/leaks_feed.json + dest/images/ from the manual leaks that are still relevant:
    unused ones, plus in-game ones for FEED_KEEP_DAYS so every app can flip them before they drop out."""
    dest = Path(dest)
    (dest / "images").mkdir(parents=True, exist_ok=True)
    cutoff = (datetime.now() - timedelta(days=FEED_KEEP_DAYS)).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT * FROM vehicles WHERE source='manual' AND (status IN ('unused','leaked') OR (status='added_to_game' AND status_changed_at>=?))",
        (cutoff,)).fetchall()
    leaks = []
    for r in rows:
        imgs = []
        for im in conn.execute("SELECT path FROM images WHERE vehicle_id=? ORDER BY id", (r["id"],)):
            src = Path(im["path"])
            if not src.is_file():
                continue
            name = hashlib.sha1(src.read_bytes()).hexdigest()[:16] + (src.suffix.lower() or ".png")
            if not (dest / "images" / name).exists():
                shutil.copy2(src, dest / "images" / name)
            imgs.append("images/" + name)
        leaks.append(dict(id=feed_id(r["name"], r["category"], r["nation"]), name=r["name"], nation=r["nation"],
                          category=r["category"], note=r["note"], status=r["status"],
                          version=r["release_version"], added=r["first_seen_date"], images=imgs))
    feed = dict(format=FEED_FORMAT, version=1, updated=now(), leaks=leaks,
                nation_overrides={k: v for k, v in load_overrides().items()})
    (dest / "leaks_feed.json").write_text(json.dumps(feed, ensure_ascii=False, indent=1), encoding="utf-8")
    return len(leaks)


def purge_archived(conn: sqlite3.Connection, days: int) -> int:
    """Delete in-game / removed entries older than `days` (0 = keep forever), with their files."""
    if days <= 0:
        return 0
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    rows = conn.execute("SELECT id, image_path FROM vehicles WHERE status NOT IN ('unused','leaked') AND status_changed_at<?", (cutoff,)).fetchall()
    for r in rows:
        shots = [i["path"] for i in conn.execute("SELECT path FROM images WHERE vehicle_id=?", (r["id"],))]
        with conn:
            conn.execute("DELETE FROM vehicles WHERE id=?", (r["id"],))
        shutil.rmtree(IMG_DIR / str(r["id"]), ignore_errors=True)
        for p in [r["image_path"], *shots]:
            if p and not conn.execute("SELECT 1 FROM vehicles WHERE image_path=?", (p,)).fetchone() \
                    and not conn.execute("SELECT 1 FROM images WHERE path=?", (p,)).fetchone():
                Path(p).unlink(missing_ok=True)
    return len(rows)
