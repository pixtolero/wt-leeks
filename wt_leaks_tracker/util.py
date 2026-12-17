"""Small shared helpers."""
from __future__ import annotations

from datetime import datetime


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")
