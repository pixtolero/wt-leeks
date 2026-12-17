"""Local cache of vehicle images."""
from __future__ import annotations

import hashlib
import shutil

import requests
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .config import IMG_DIR
from .db import connect
from .http import http_get

def download_image(url: str) -> Path | None:
    """Download an image once into IMG_DIR/site: that file is the permanent copy."""
    ext = Path(url.split("?")[0]).suffix.lower()
    ext = ext if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif") else ".png"
    dest = IMG_DIR / "site" / (hashlib.sha1(url.encode()).hexdigest()[:20] + ext)
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    if not url.startswith("http"):            # local file (feed read from disk)
        src = Path(url)
        if not src.is_file():
            return None
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        return dest
    try:
        r = http_get(url, timeout=30)
        r.raise_for_status()
        if not r.headers.get("content-type", "image/").startswith("image/") or len(r.content) > 25_000_000:
            return None
    except requests.RequestException:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(r.content)
    tmp.replace(dest)
    return dest


def cache_images(conn: sqlite3.Connection, only_id: int | None = None, workers: int = 6) -> int:
    """Fetch the images of gszabi99 entries that have no local copy yet. Returns how many arrived."""
    sql = "SELECT id, image_url, image_path FROM vehicles WHERE source IN ('gszabi99','community') AND image_url<>''"
    rows = [r for r in conn.execute(sql + (" AND id=?" if only_id else ""), (only_id,) if only_id else ())
            if not (r["image_path"] and Path(r["image_path"]).is_file())]
    if not rows:
        return 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        paths = list(pool.map(lambda r: download_image(r["image_url"]), rows))
    n = 0
    with conn:
        for r, p in zip(rows, paths):
            if p is not None:
                conn.execute("UPDATE vehicles SET image_path=? WHERE id=?", (str(p), r["id"]))
                n += 1
    return n


def cache_vehicle_image(vid: int) -> bool:
    conn = connect()
    try:
        cache_images(conn, only_id=vid)
        row = conn.execute("SELECT image_path FROM vehicles WHERE id=?", (vid,)).fetchone()
        return bool(row and row["image_path"] and Path(row["image_path"]).is_file())
    finally:
        conn.close()

