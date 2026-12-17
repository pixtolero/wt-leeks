"""WT Vehicles API: detect newly appearing identifiers between two syncs."""
from __future__ import annotations

import re
import sqlite3
import urllib.parse

import requests

from .config import UNKNOWN_NATION
from .db import log_event
from .http import WT_API_USER_AGENT, http_get
from .i18n import tr
from .matching import _plain, name_variants
from .util import now

WT_API_BASE = "https://wtvehiclesapi.duckdns.org/api"
WT_API_TIMEOUT = 30
WT_API_COUNTRIES = {
    "usa": "USA", "germany": "Germany", "ussr": "USSR", "britain": "Britain",
    "japan": "Japan", "china": "China", "italy": "Italy", "france": "France",
    "sweden": "Sweden", "israel": "Israel",
}
WT_API_TYPES = {
    "Aircraft": {"fighter", "assault", "bomber"},
    "Helicopters": {"attack_helicopter", "utility_helicopter"},
    "Ground": {"tank", "light_tank", "medium_tank", "heavy_tank", "tank_destroyer",
               "spaa", "lbv", "mbv", "hbv", "exoskeleton"},
    "Naval": {"ship", "destroyer", "light_cruiser", "boat", "heavy_boat", "barge",
              "frigate", "heavy_cruiser", "battlecruiser", "battleship", "submarine"},
}


def fetch_wt_api_vehicles() -> list[dict]:
    """Fetch the complete API catalogue. The API caps each page at 200 entries."""
    out: list[dict] = []
    page = 0
    while page < 100:
        r = http_get(
            WT_API_BASE + "/vehicles",
            params={"limit": 200, "page": page, "excludeEventVehicles": "false",
                    "excludeKillstreak": "true"},
            timeout=WT_API_TIMEOUT,
            user_agent=WT_API_USER_AGENT,
        )
        r.raise_for_status()
        batch = r.json()
        if not isinstance(batch, list):
            raise ValueError("WT Vehicles API returned an unexpected response")
        if not batch:
            if page == 0:
                raise ValueError("WT Vehicles API returned an empty vehicle list")
            break
        out.extend(v for v in batch if isinstance(v, dict) and v.get("identifier"))
        if len(batch) < 200:
            break
        page += 1
    if page >= 100:
        raise ValueError("WT Vehicles API pagination limit reached")
    if not out:
        raise ValueError("WT Vehicles API returned no usable vehicle identifiers")
    return out


def _wt_api_match_score(name: str, identifier: str) -> int:
    """Match only a complete normalized name inside the API identifier."""
    ident = _plain(identifier.replace("_", " "))
    scores = [len(v) for v in name_variants(name)
              if len(v) >= 4 and re.search(r"(?<![a-z0-9])" + re.escape(v) + r"(?![a-z0-9])", ident)]
    return max(scores, default=0)


def _wt_api_category_matches(category: str, vehicle_type: str) -> bool:
    if category in ("Aircraft", "Helicopters", "Ground", "Naval"):
        return vehicle_type in WT_API_TYPES[category]
    return False


def _wt_api_detail_version(identifier: str) -> str:
    """The detail endpoint exposes the exact datamine/game version for this vehicle."""
    try:
        url = WT_API_BASE + "/vehicles/" + urllib.parse.quote(identifier, safe="")
        r = http_get(url, timeout=WT_API_TIMEOUT, user_agent=WT_API_USER_AGENT)
        r.raise_for_status()
        data = r.json()
        return str(data.get("version") or "") if isinstance(data, dict) else ""
    except (requests.RequestException, ValueError, TypeError):
        return ""


def apply_wt_api_sync(conn: sqlite3.Connection) -> dict:
    """Use newly appearing API identifiers to flip only confidently matched tracked leaks."""
    catalogue = fetch_wt_api_vehicles()
    ts = now()
    existing = {r["identifier"]: r for r in conn.execute("SELECT * FROM wt_api_vehicles")}
    first_run = not existing
    new_records = [v for v in catalogue if str(v["identifier"]) not in existing]
    additions = []
    for v in catalogue:
        identifier = str(v["identifier"])
        if identifier in existing:
            continue
        additions.append((identifier, str(v.get("country") or "").lower(),
                          str(v.get("vehicle_type") or ""), ts, 1 if first_run else 0))

    # First sync is a baseline, not evidence of a recent in-game addition.
    # On later syncs, only identifiers first appearing after a leak was tracked can match.
    if additions:
        with conn:
            conn.executemany(
                "INSERT OR IGNORE INTO wt_api_vehicles(identifier,country,vehicle_type,first_seen,baseline) VALUES (?,?,?,?,?)",
                additions,
            )

    if first_run or not new_records:
        return {"api_in_game": 0, "api_new": len(new_records), "api_baseline": len(catalogue) if first_run else 0}

    # Keep the API snapshot in the DB and match by identifier, country and vehicle class.
    eligible = [v for v in catalogue if str(v["identifier"]) not in existing]
    leaks = conn.execute("SELECT * FROM vehicles WHERE status IN ('unused','leaked')").fetchall()
    matched, claimed = 0, set()
    for leak in leaks:
        candidates = []
        for api_v in eligible:
            identifier = str(api_v["identifier"])
            if identifier in claimed:
                continue
            nation = WT_API_COUNTRIES.get(str(api_v.get("country") or "").lower(), UNKNOWN_NATION)
            vtype = str(api_v.get("vehicle_type") or "")
            if leak["nation"] != UNKNOWN_NATION and nation != leak["nation"]:
                continue
            if not _wt_api_category_matches(leak["category"], vtype):
                continue
            score = _wt_api_match_score(leak["name"], identifier)
            if score:
                candidates.append((score, identifier, api_v))
        if not candidates:
            continue
        best_score = max(c[0] for c in candidates)
        best = [c for c in candidates if c[0] == best_score]
        if len(best) != 1:
            continue                         # ambiguous identifiers are never auto-marked
        _, identifier, api_v = best[0]
        version = _wt_api_detail_version(identifier)
        with conn:
            conn.execute(
                "INSERT OR IGNORE INTO api_match_reviews(vehicle_id,identifier,version,detected_at,decision) VALUES (?,?,?,?,'pending')",
                (leak["id"], identifier, version, ts),
            )
            log_event(conn, leak["id"], "api_match_pending", ts,
                      identifier=identifier, version=version or tr("d.unknown"))
        claimed.add(identifier)
        matched += 1
    return {"api_review": matched, "api_in_game": 0, "api_new": len(new_records), "api_baseline": 0}

