"""Shared HTTP layer: per-thread sessions with retry/backoff, plus a small ETag cache."""
from __future__ import annotations

import threading

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import DATA_DIR, __version__

USER_AGENT = f"wt-leak-tracker/{__version__}"
WT_API_USER_AGENT = f"WT-Leaks-Tracker/{__version__}"

_RETRY = Retry(
    total=3,
    connect=3,
    read=3,
    backoff_factor=1.0,
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=frozenset(("GET", "HEAD")),
)

# Per-thread session: requests.Session is not thread-safe.
_local = threading.local()


def _get_session() -> requests.Session:
    session = getattr(_local, "session", None)
    if session is None:
        session = requests.Session()
        adapter = HTTPAdapter(max_retries=_RETRY)
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        _local.session = session
    return session


CACHE_DIR = DATA_DIR / "cache"


def http_get(url: str, *, timeout: int = 30, params: dict | None = None,
             user_agent: str = USER_AGENT) -> requests.Response:
    return _get_session().get(url, params=params, timeout=timeout, headers={"User-Agent": user_agent})


def get_cached(key: str, url: str, *, timeout: int = 30, max_bytes: int | None = None) -> tuple[str, bool]:
    """GET with If-None-Match caching under DATA_DIR/cache.

    Returns (text, changed). On 304 the cached body is returned unchanged.
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    etag_file = CACHE_DIR / f"{key}.etag"
    body_file = CACHE_DIR / f"{key}.body"
    headers = {"User-Agent": USER_AGENT}
    if etag_file.is_file() and body_file.is_file():
        headers["If-None-Match"] = etag_file.read_text(encoding="utf-8")
    r = _get_session().get(url, timeout=timeout, headers=headers)
    if r.status_code == 304 and body_file.is_file():
        return body_file.read_text(encoding="utf-8"), False
    r.raise_for_status()
    if max_bytes is not None and len(r.content) > max_bytes:
        raise ValueError(f"response too large: {len(r.content)} bytes")
    r.encoding = "utf-8"
    text = r.text
    etag = r.headers.get("ETag")
    if etag:
        etag_file.write_text(etag, encoding="utf-8")
    else:
        etag_file.unlink(missing_ok=True)
    body_file.write_text(text, encoding="utf-8")
    return text, True
