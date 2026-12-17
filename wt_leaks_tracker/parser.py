"""Parsing of the gszabi99 page: current snapshot + changelog."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup, Comment, NavigableString

from .config import FLAG_TO_NATION, SITE_URL, UNKNOWN_NATION
from .http import get_cached
from .matching import infer_nation, make_uid

_TITLE_PREFIX = re.compile(r"^(?:Kingdom|Republic|Federal Republic|People's Republic|Commonwealth) of (?:the )?", re.I)

SNAPSHOT_IDS = {  # id HTML de la liste -> (catégorie par défaut, origine)
    "aircraft1": ("Aircraft", "unused"), "ground1": ("Ground", "unused"), "naval1": ("Naval", "unused"),
    "aircraft9": ("Aircraft", "leaked"), "ground9": ("Ground", "leaked"),
    "aircraft10": ("Aircraft", "leaked"), "ground10": ("Ground", "leaked"),
}
SECTION_CAT = {
    "planes": "Aircraft", "aircraft": "Aircraft", "helicopters": "Helicopters", "tanks": "Ground",
    "ground": "Ground", "ground vehicles": "Ground", "other": "Ground", "naval": "Naval",
    "ships": "Naval", "naval vehicles": "Naval",
}
SKIP_SECTIONS = {"towed cannons"}
HEAD_RE = re.compile(
    r"^(Added|Removed) (unused|leaked) (aircraft|model aircraft|ground vehicles|tanks|naval vehicles|vehicle folders):?$"
)
TAIL_UNUSED = re.compile(r"\s+–\s+(<?\d+(?:\.\d+){2,})\s*/\s*(<?\d{4}-\d{2}-\d{2})\s*$")
TAIL_DATE = re.compile(r"\s+–\s+(<?\d{4}-\d{2}-\d{2})\s*$")
REASON_RE = re.compile(r",\s+(as .*)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VERSION_RE = re.compile(r"\((\d+\.\d+\.\d+\.\d+)\)")


def _classes(el) -> list[str]:
    return el.get("class") or []


def _is_flag(el) -> bool:
    return getattr(el, "name", None) == "span" and "fi" in _classes(el)


def flag_code(el) -> str:
    for c in _classes(el):
        if c.startswith("fi-"):
            return c[3:]
    return ""


def nation_from_flag(el) -> str:
    code = flag_code(el)
    if code in FLAG_TO_NATION:
        return FLAG_TO_NATION[code]
    title = _TITLE_PREFIX.sub("", el.get("title") or "").strip()
    return title or code.upper() or UNKNOWN_NATION


def flat_text(node) -> str:
    """Texte d'un <li> hors sous-listes ; un drapeau devient son code ([CN])."""
    out = []
    for c in node.children:
        if isinstance(c, Comment):
            continue
        if isinstance(c, NavigableString):
            out.append(str(c))
        elif c.name in ("ul", "details", "img"):
            continue
        elif c.name == "span" and "tooltip" in _classes(c):
            continue
        elif _is_flag(c):
            out.append(flag_code(c).upper())
        else:
            out.append(flat_text(c))
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _direct_flag(li):
    for c in li.children:
        if _is_flag(c):
            return c
    return None


def _is_header(li) -> bool:
    text = flat_text(li)
    flag = _direct_flag(li)
    if flag is not None:
        return text == flag_code(flag).upper() + ":"
    return text.endswith(":") and li.find("a") is None and " – " not in text


def _apply_header(ctx: dict, li) -> dict:
    new = dict(ctx)
    flag = _direct_flag(li)
    if flag is not None:
        new["nation"] = nation_from_flag(flag)
        return new
    label = flat_text(li)[:-1].strip().lower()
    if label in SKIP_SECTIONS:
        new["skip"] = True
    elif label in SECTION_CAT:
        new["cat"] = SECTION_CAT[label]
        new["skip"] = False
    return new


def _walk(ul, ctx: dict, emit) -> None:
    """Parcourt une <ul> : un en-tête (nation / section) s'applique à la <ul> qui le suit."""
    pending = ctx
    for ch in ul.children:
        name = getattr(ch, "name", None)
        if name == "li":
            if _is_header(ch):
                pending = _apply_header(ctx, ch)
            else:
                if not ctx.get("skip"):
                    emit(ch, ctx)
                pending = ctx
            for sub in ch.find_all("ul", recursive=False):
                _walk(sub, pending, emit)
        elif name == "ul":
            _walk(ch, pending, emit)
            pending = ctx


def _split_top_level(text: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _image_url(li) -> str:
    a = li.find("a", class_="tooltip", href=True)   # tooltip links are images; "link" ones are web pages
    if not a:
        return ""
    href = a["href"]
    return href if href.startswith("http") else SITE_URL + href.lstrip("/")


def _entry_nation(li, ctx) -> str:
    if ctx.get("nation"):
        return ctx["nation"]
    inline = li.find("span", class_="fi")
    return nation_from_flag(inline) if inline is not None else UNKNOWN_NATION


def _parse_snapshot_item(li, ctx: dict, origin: str):
    text = flat_text(li)
    ver = first_date = ""
    note = ""
    m = TAIL_UNUSED.search(text)
    if m:
        ver, first_date, text = m.group(1), m.group(2), text[: m.start()]
    else:
        m = TAIL_DATE.search(text)
        if m:
            first_date, text = m.group(1), text[: m.start()]
    if origin == "leaked" and " – " in text:
        text, author = text.rsplit(" – ", 1)
        note = f"Leak source: {author.strip()}"
        src = li.find("a", class_="link", href=True)
        if src:
            note += f" — {src['href']}"
    name = text.strip()
    if not name:
        return None
    raw_nation = _entry_nation(li, ctx)
    nation = raw_nation if raw_nation != UNKNOWN_NATION else (infer_nation(name) or UNKNOWN_NATION)
    cat = ctx["cat"]
    return dict(
        name=name, nation=nation, category=cat, origin=origin, note=note,
        first_seen_date=first_date, first_seen_version=ver, image_url=_image_url(li),
        uid=make_uid(cat, raw_nation, name),   # uid never depends on the inferred nation
    )


def classify_reason(reason: str) -> str:
    r = reason.lower()
    if re.search(r"added back to the files|added to the files", r):
        return "relisted"
    if re.search(r"removed from the files", r):
        return "removed"
    if re.search(r"added to (?:the )?(?:main )?game|added to wt\b", r):
        return "in_game"
    return "other"


def parse_snapshot(soup: BeautifulSoup) -> list[dict]:
    items, seen = [], set()
    for list_id, (cat, origin) in SNAPSHOT_IDS.items():
        ul = soup.find(id=list_id)
        if ul is None:
            continue

        def emit(li, ctx, origin=origin):
            it = _parse_snapshot_item(li, ctx, origin)
            if it and it["uid"] not in seen:
                seen.add(it["uid"])
                items.append(it)

        _walk(ul, {"cat": cat, "nation": None, "skip": False}, emit)
    return items


def parse_changelog(soup: BeautifulSoup) -> list[dict]:
    events: list[dict] = []
    for det in soup.find_all("details"):
        summ = det.find("summary", recursive=False)
        day = summ.get_text(strip=True) if summ else ""
        if not DATE_RE.match(day):
            continue
        first_li = det.find("li")
        vm = VERSION_RE.search(first_li.get_text()) if first_li else None
        version = vm.group(1) if vm else ""
        for head in det.find_all("li"):
            hm = HEAD_RE.match(flat_text(head))
            ul = head.find_next_sibling("ul") if hm else None
            if not hm or ul is None:
                continue
            action, origin, kind = hm.group(1).lower(), hm.group(2), hm.group(3)
            default_cat = {"ground vehicles": "Ground", "tanks": "Ground", "naval vehicles": "Naval"}.get(kind, "Aircraft")
            split_commas = kind == "vehicle folders"

            def emit(li, ctx, action=action, origin=origin, day=day, version=version, split=split_commas):
                text = flat_text(li)
                rm = REASON_RE.search(text)
                reason = rm.group(1) if rm else ""
                if rm:
                    text = text[: rm.start()]
                m = TAIL_UNUSED.search(text) or TAIL_DATE.search(text)
                if m:
                    text = text[: m.start()]
                names = _split_top_level(text) if split else [text.strip()]
                nation = _entry_nation(li, ctx)
                for n in names:
                    if not n:
                        continue
                    events.append(dict(
                        date=day, version=version, action=action, origin=origin, category=ctx["cat"],
                        nation=nation, name=n, uid=make_uid(ctx["cat"], nation, n),
                        reason=reason, reason_class=classify_reason(reason) if reason else action,
                    ))

            _walk(ul, {"cat": default_cat, "nation": None, "skip": False}, emit)
    return events


def parse_site(html: str) -> tuple[list[dict], list[dict]]:
    soup = BeautifulSoup(html, "html.parser")
    return parse_snapshot(soup), parse_changelog(soup)


def fetch_site() -> str:
    text, _ = get_cached("site", SITE_URL, timeout=60)
    return text

