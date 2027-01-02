"""Small shared helpers."""
from __future__ import annotations

import html
import re
from datetime import datetime

_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _trim_url(url: str) -> str:
    """Drop the punctuation that ends a sentence, but keep brackets that belong to the address."""
    pairs = {")": "(", "]": "[", "}": "{"}
    while url and url[-1] in ".,;:!?)]}":
        opening = pairs.get(url[-1])
        if opening and url.count(opening) >= url.count(url[-1]):
            break
        url = url[:-1]
    return url


def linkify(text: str) -> str:
    """Pango markup for `text`: http(s) addresses become links, everything else is escaped."""
    text = _CONTROL_RE.sub("", text)
    out, pos = [], 0
    for m in _URL_RE.finditer(text):
        url = _trim_url(m.group())
        if not url.partition("://")[2]:
            continue
        safe = html.escape(url)
        out += [html.escape(text[pos:m.start()]), f'<a href="{safe}">{safe}</a>']
        pos = m.start() + len(url)
    out.append(html.escape(text[pos:]))
    return "".join(out)
