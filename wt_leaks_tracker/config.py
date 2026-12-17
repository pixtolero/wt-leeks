"""Application-wide paths, identifiers and tunables."""
from __future__ import annotations

import os
from pathlib import Path

__version__ = "0.1.6"

APP_ID = "io.github.pixtolero.WTLeaksTracker"
SITE_URL = "https://gszabi99.github.io/"
DATA_DIR = Path(
    os.environ.get("WT_LEAKS_TRACKER_HOME")
    or Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "wt-leak-tracker"
)
DB_PATH = DATA_DIR / "leaks.db"
IMG_DIR = DATA_DIR / "images"

CATEGORIES = ["Aircraft", "Helicopters", "Ground", "Naval", "Other"]
STATUS_CLASS = {"unused": "badge-unused", "leaked": "badge-leaked", "added_to_game": "badge-ingame", "removed_from_files": "badge-removed"}

# Ordre des nations dans War Thunder ; les autres suivent par ordre alphabétique.
NATIONS = ["USA", "Germany", "USSR", "Britain", "Japan", "China", "Italy", "France", "Sweden", "Israel"]
FLAG_TO_NATION = {
    "us": "USA", "de": "Germany", "ru": "USSR", "su": "USSR", "gb": "Britain", "jp": "Japan",
    "cn": "China", "it": "Italy", "fr": "France", "se": "Sweden", "il": "Israel",
    "gr": "Greece", "be": "Belgium", "es": "Spain", "th": "Thailand", "nl": "Netherlands",
    "fi": "Finland", "ro": "Romania", "ua": "Ukraine", "za": "South Africa", "pl": "Poland",
    "cz": "Czechia", "hu": "Hungary", "in": "India", "kr": "South Korea", "tw": "Taiwan",
}
UNKNOWN_NATION = "Unknown"

DEFAULT_FEED_URL = "https://raw.githubusercontent.com/pixtolero/wt-leeks/main/leaks_feed.json"  # Maintainer community feed
FEED_FORMAT = "wt-leeks-feed"
FEED_KEEP_DAYS = 14          # in-game leaks stay in the exported feed this long so apps can flip them
DEFAULT_ARCHIVE_DAYS = 30    # in-game / removed entries are deleted after this many days (0 = never)
OVERRIDES_FILE = DATA_DIR / "nation_overrides.json"

FUZZY_THRESHOLD = 0.85   # seuil du matching flou (difflib) pour les leaks manuels
MATCH_GRACE_DAYS = 14    # un ajout en jeu peut précéder de ≤ 14 j la saisie du leak manuel


class SyncError(Exception):
    pass
