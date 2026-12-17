"""Interface translations, loaded from locales/<code>.json."""
from __future__ import annotations

import json
from pathlib import Path

from .config import UNKNOWN_NATION

LOCALES_DIR = Path(__file__).resolve().parent / "locales"

_DATA: dict[str, dict] = {}
for _p in sorted(LOCALES_DIR.glob("*.json")):
    _DATA[_p.stem] = json.loads(_p.read_text(encoding="utf-8"))

LANGS = {"en": "English", "fr": "Français", "es": "Español", "de": "Deutsch", "ru": "Русский", "it": "Italiano"}
LANG = "en"
STR = {code: d.get("messages", {}) for code, d in _DATA.items()}


def set_lang(code: str) -> None:
    global LANG
    LANG = code if code in LANGS else "en"


def tr(key: str, **kw) -> str:
    s = STR.get(LANG, {}).get(key) or STR["en"].get(key, key)
    return s.format(**kw) if kw else s


def status_label(status: str) -> str:
    return tr("status." + status)


def nation_display(n: str) -> str:
    nations = _DATA.get(LANG, {}).get("nations") or {}
    return nations.get(n, "Unknown nation" if n == UNKNOWN_NATION else n)


def category_display(c: str) -> str:
    categories = _DATA.get(LANG, {}).get("categories") or {}
    return categories.get(c, c)


def event_text(raw: str) -> str:
    """History entries are stored as {"k": key, "a": args} so they follow the UI language."""
    try:
        d = json.loads(raw)
        args = d.get("a", {})
        label = tr("ev." + d["k"], **args)
        previous, current = args.get("previous_status"), args.get("new_status")
        if previous and current and previous != current:
            label += f" ({status_label(previous)} → {status_label(current)})"
        return label
    except (ValueError, KeyError, TypeError):
        return raw   # entries written by an older version (plain text)
