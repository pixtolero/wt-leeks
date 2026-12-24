"""Public API re-exports, so `import wt_leak_tracker` keeps working."""
from __future__ import annotations

from .config import (
    APP_ID,
    CATEGORIES,
    DATA_DIR,
    DB_PATH,
    DEFAULT_ARCHIVE_DAYS,
    DEFAULT_FEED_URL,
    FEED_FORMAT,
    IMG_DIR,
    NATIONS,
    OVERRIDES_FILE,
    SITE_URL,
    STATUS_CLASS,
    UNKNOWN_NATION,
    __version__,
)
from .db import SCHEMA, connect, get_setting, is_confirmed_in_game, log_event
from .feed import apply_feed, export_feed, fetch_feed, feed_id, purge_archived
from .http import USER_AGENT, get_cached, http_get
from .i18n import (
    LANG,
    LANGS,
    category_display,
    event_text,
    nation_display,
    set_lang,
    status_label,
    tr,
)
from .images import cache_images, cache_vehicle_image, download_image
from .matching import (
    infer_nation,
    load_overrides,
    make_uid,
    match_score,
    name_variants,
    norm_name,
)
from .parser import fetch_site, parse_changelog, parse_site, parse_snapshot
from .report import export_status_csv, export_status_markdown, export_status_pdf, export_status_xml
from .store import Store, category_key, nation_key
from .sync import SyncError, apply_sync, format_counts, match_manual, run_sync
from .util import now
from .wtapi import WT_API_BASE, apply_wt_api_sync, fetch_wt_api_vehicles

__all__ = [
    "APP_ID", "CATEGORIES", "DATA_DIR", "DB_PATH", "DEFAULT_ARCHIVE_DAYS", "DEFAULT_FEED_URL",
    "FEED_FORMAT", "IMG_DIR", "LANG", "LANGS", "NATIONS", "OVERRIDES_FILE", "SCHEMA", "SITE_URL",
    "STATUS_CLASS", "SyncError", "UNKNOWN_NATION", "USER_AGENT", "WT_API_BASE", "__version__",
    "apply_feed", "apply_sync", "apply_wt_api_sync", "cache_images", "cache_vehicle_image",
    "category_display", "category_key", "connect", "download_image", "event_text",
    "export_feed", "export_status_csv", "export_status_markdown", "export_status_pdf", "export_status_xml", "fetch_feed", "fetch_site",
    "fetch_wt_api_vehicles", "format_counts", "get_cached", "get_setting", "http_get",
    "infer_nation", "is_confirmed_in_game", "load_overrides", "log_event", "make_uid",
    "match_manual", "match_score", "name_variants", "nation_display", "nation_key", "norm_name",
    "now", "parse_changelog", "parse_site", "parse_snapshot", "feed_id", "purge_archived", "run_sync",
    "set_lang", "status_label", "Store", "tr",
]
