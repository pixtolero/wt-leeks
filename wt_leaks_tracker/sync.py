"""Synchronisation: apply the parsed site to the database, then the feed and the WT Vehicles API."""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from pathlib import Path

from .config import (
    DEFAULT_ARCHIVE_DAYS,
    DEFAULT_FEED_URL,
    FUZZY_THRESHOLD,
    MATCH_GRACE_DAYS,
    SyncError,
)
from .db import _set_status, connect, get_setting, is_confirmed_in_game, log_event
from .feed import _norm_nation, apply_feed, fetch_feed, purge_archived
from .i18n import tr
from .images import cache_images
from .matching import category_group, load_overrides, match_score, norm_name
from .parser import fetch_site, parse_site
from .util import now
from .wtapi import apply_wt_api_sync

# Whitelist of column names allowed in dynamic UPDATE statements.
_ALLOWED_UPDATE_COLS = frozenset({
    "name", "nation", "category", "note", "image_url",
    "first_seen_date", "first_seen_version", "origin",
})

def apply_sync(conn: sqlite3.Connection, items: list[dict], events: list[dict], overrides: dict | None = None) -> dict:
    """Met la base à jour depuis la page (liste actuelle + changelog). Idempotent."""
    if not items:
        raise SyncError(tr("sync.empty"))
    cnt = dict(new=0, in_game=0, removed=0, relisted=0, manual=0, additions=0)
    ts = now()
    for it in items:                       # manual / feed corrections win over the guess
        ov = (overrides or {}).get(it["name"].strip().lower())
        if ov:
            it["nation"] = _norm_nation(ov)

    prev = conn.execute("SELECT * FROM vehicles WHERE source='gszabi99'").fetchall()
    prev_unused = [r for r in prev if r["status"] == "unused"]
    if len(prev_unused) > 20 and len(items) < 0.5 * len(prev_unused):
        raise SyncError(tr("sync.suspect", got=len(items), known=len(prev_unused)))

    with conn:
        # 1. mémoire des ajouts en jeu (sert au matching des leaks manuels)
        for e in events:
            if e["action"] == "removed" and e["reason_class"] == "in_game":
                cur = conn.execute(
                    "INSERT OR IGNORE INTO game_additions(name,name_norm,uid,category,nation,version,date) VALUES (?,?,?,?,?,?,?)",
                    (e["name"], norm_name(e["name"]), e["uid"], e["category"], e["nation"], e["version"], e["date"]),
                )
                cnt["additions"] += cur.rowcount

        # 2. liste actuelle : nouveautés / réapparitions
        by_uid = {r["uid"]: r for r in prev}
        snap_uids = set()
        for it in items:
            snap_uids.add(it["uid"])
            row = by_uid.get(it["uid"])
            ev_key = "detected_leaked" if it["origin"] == "leaked" else "detected_files"
            confirmed = is_confirmed_in_game(conn, "gszabi99", it["uid"])
            if row is None:
                if confirmed:
                    continue                  # confirmed in game, then purged: do not bring it back
                cur = conn.execute(
                    """INSERT INTO vehicles(name,name_norm,uid,nation,category,source,origin,status,note,
                       first_seen_date,first_seen_version,image_url,tracked_at,status_changed_at)
                       VALUES (?,?,?,?,?,'gszabi99',?,'unused',?,?,?,?,?,?)""",
                    (it["name"], norm_name(it["name"]), it["uid"], it["nation"], it["category"], it["origin"],
                     it["note"], it["first_seen_date"], it["first_seen_version"], it["image_url"], ts, ts),
                )
                assert cur.lastrowid is not None
                log_event(conn, cur.lastrowid, ev_key, ts)
                cnt["new"] += 1
                continue
            fields = dict(image_url=it["image_url"], first_seen_date=it["first_seen_date"],
                          first_seen_version=it["first_seen_version"], origin=it["origin"])
            if not row["user_edited"]:
                fields.update(name=it["name"], nation=it["nation"], category=it["category"])
                if not row["note"]:
                    fields["note"] = it["note"]
            fields = {k: v for k, v in fields.items() if k in _ALLOWED_UPDATE_COLS}
            sets = ", ".join(f"{k}=?" for k in fields)
            conn.execute(f"UPDATE vehicles SET {sets} WHERE id=?", (*fields.values(), row["id"]))
            if row["status"] != "unused" and not (confirmed and row["status"] == "added_to_game"):
                _set_status(conn, row["id"], "unused", "relisted", ts=ts)
                cnt["relisted"] += 1

        # 3. disparus de la liste : ajoutés en jeu ou retirés des fichiers ?
        removals = [e for e in events if e["action"] == "removed"]
        for row in prev_unused:
            if row["uid"] in snap_uids:
                continue
            grp = category_group(row["category"])
            cands = [e for e in removals if category_group(e["category"]) == grp
                     and (e["uid"] == row["uid"] or norm_name(e["name"]) == row["name_norm"])]
            ev = max(cands, key=lambda e: e["date"]) if cands else None
            if ev and ev["reason_class"] == "in_game":
                _set_status(conn, row["id"], "added_to_game", "in_game_site", ev["version"], ts, date=ev["date"])
                cnt["in_game"] += 1
            else:
                if ev and ev["reason"]:
                    _set_status(conn, row["id"], "removed_from_files", "removed_reason", ts=ts, reason=ev["reason"])
                else:
                    _set_status(conn, row["id"], "removed_from_files", "removed_unknown", ts=ts)
                cnt["removed"] += 1

        # 4. leaks manuels : correspondance avec les ajouts en jeu connus
        cnt["manual"] = match_manual(conn, ts)
        conn.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('last_sync', ?)", (ts,))
    return cnt


def match_manual(conn: sqlite3.Connection, ts: str | None = None) -> int:
    ts = ts or now()
    adds = conn.execute("SELECT * FROM game_additions").fetchall()
    if not adds:
        return 0
    n = 0
    for v in conn.execute("SELECT * FROM vehicles WHERE source='manual' AND status='unused'").fetchall():
        cutoff = (date.fromisoformat(v["tracked_at"][:10]) - timedelta(days=MATCH_GRACE_DAYS)).isoformat()
        grp = category_group(v["category"])
        best, best_score = None, 0.0
        for a in adds:
            if a["date"] < cutoff or category_group(a["category"]) != grp:
                continue
            s = match_score(v["name"], a["name"])
            if s > best_score or (s == best_score and best and a["date"] > best["date"]):
                best, best_score = a, s
        if best is not None and best_score >= FUZZY_THRESHOLD:
            _set_status(conn, v["id"], "added_to_game", "auto_match", best["version"], ts,
                        name=best["name"], date=best["date"], score=f"{best_score:.0%}")
            n += 1
    return n



def run_sync(html: str | None = None, db_path: Path | None = None, on_applied=None, download: bool = True) -> dict:
    """Site sync + community feed, then housekeeping, then image download (best effort)."""
    items, events = parse_site(html if html is not None else fetch_site())
    conn = connect(db_path)
    try:
        feed, feed_url, feed_error = None, get_setting(conn, "feed_url", DEFAULT_FEED_URL).strip(), ""
        overrides = load_overrides()
        if feed_url:
            try:
                feed = fetch_feed(feed_url)
                overrides = {**{str(k).strip().lower(): str(v) for k, v in (feed.get("nation_overrides") or {}).items()},
                             **overrides}
            except Exception as e:             # feed down: the site data still syncs
                feed_error = str(e) or e.__class__.__name__
        counts = apply_sync(conn, items, events, overrides)
        counts.update(feed_new=0, feed_changed=0, feed_removed=0, feed_error=feed_error)
        if feed is not None:
            counts.update(apply_feed(conn, feed, feed_url))
        counts.update(api_in_game=0, api_new=0, api_baseline=0, api_error="")
        try:
            counts.update(apply_wt_api_sync(conn))
        except Exception as e:             # API down: gszabi99 and community sync remain usable
            counts["api_error"] = str(e) or e.__class__.__name__
        counts["purged"] = purge_archived(conn, int(get_setting(conn, "archive_days", str(DEFAULT_ARCHIVE_DAYS)) or 0))
        if on_applied:
            on_applied(counts)
        if download:
            try:
                cache_images(conn)
            except Exception:   # images are best-effort; retried on the next sync
                pass
        return counts
    finally:
        conn.close()


def format_counts(c: dict) -> str:
    out = tr("sync.counts", new=c["new"], in_game=c["in_game"], removed=c["removed"], manual=c["manual"])
    if c.get("feed_new"):
        out += " · " + tr("sync.feed", n=c["feed_new"])
    if c.get("feed_error"):
        out += " · " + tr("sync.feed_error", err=c["feed_error"])
    if c.get("api_review"):
        out += " · " + tr("sync.api_review", n=c["api_review"])
    if c.get("api_in_game"):
        out += " · " + tr("sync.api_in_game", n=c["api_in_game"])
    if c.get("api_error"):
        out += " · " + tr("sync.api_error", err=c["api_error"])
    return out

