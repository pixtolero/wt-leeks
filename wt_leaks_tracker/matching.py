"""Vehicle-name normalisation and fuzzy matching."""
from __future__ import annotations

import difflib
import json
import re
import unicodedata

from .config import OVERRIDES_FILE

_QUALIFIER_RE = re.compile(
    r"\s*\((?:[^()]*(?:only|texture|statcard|references|last seen|old model|previous)[^()]*)\)", re.I
)


def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s)).strip()


def name_variants(name: str) -> set[str]:
    """Formes normalisées servant au matching : complète et « de base » (sans parenthèses)."""
    n = re.sub(r"\[[^\]]*\]", " ", name)          # retire les drapeaux [US]
    n = _QUALIFIER_RE.sub("", n)                   # retire (texture only)…
    base = re.sub(r"\([^)]*\)", " ", n)
    return {v for v in (_plain(n), _plain(base)) if v}


def norm_name(name: str) -> str:
    return _plain(re.sub(r"\[[^\]]*\]", " ", _QUALIFIER_RE.sub("", name)))


# Aircraft on the gszabi99 page have no nation header: deduce it from the designation.
_NATION_PATTERNS = [
    ("Sweden", r"^(?:[JABS] ?\d|JAS|Saab|Sk ?\d)"),
    ("USA", r"^(?:[ABFP]-\d|PB[JY]|PV-|SB2C|TBD|TBF|SBD|F\d[FU]\b|F\d[FU]-|AV-8|AH-\d|UH-\d|OH-\d)"),
    ("Germany", r"^(?:Bf|Me|He|Ju|Do|Fw|Ar|Hs|Ta)\b"),
    ("USSR", r"^(?:Il-|LaGG|MiG-|I-\d|DB-\d|SB ?2|SB-\d|Su-|K-37|Yak|La-|Tu-|Pe-|Ka-|Mi-)"),
    ("Japan", r"^(?:Ki ?-?\d|[ABDGHJNP]\d[AMKYN]\d?|Mitsubishi|Nakajima|Kawasaki)"),
    ("Italy", r"^(?:C\. ?\d|Re\.|S\.M\.|G\. ?\d|MC\.?|Fiat|Macchi|Breda)"),
    ("Britain", r"^(?:Havoc|Hunter|Hurricane|Lincoln|Maryland|Mohawk|Fairey|Jaguar|Spitfire|Typhoon|Tempest|Lancaster|"
                r"Mosquito|Beaufighter|Vampire|Meteor|Harrier|Lightning|Gnat|Hawk|Sea |Firefly|Wellington|Halifax)"),
    ("France", r"^(?:Mirage|Rafale|Etendard|Étendard|Ouragan|Vautour|Mystère|Super Myst|MD ?\d|SO ?\d|Alpha Jet|M\.S\.|"
               r"Potez|Bloch|Dewoitine|Caudron|Morane)"),
    ("China", r"^(?:J-\d|JH-|Q-5|H-6|FC-1|A-5\b)"),
    ("Israel", r"^(?:Kfir|Nesher|Shahak|Sa'ar)"),
]


def infer_nation(name: str) -> str | None:
    n = re.sub(r"\s*\([^)]*\)", "", name).strip()
    for nation, pat in _NATION_PATTERNS:
        if re.search(pat, n, re.I if nation != "Japan" else 0):
            return nation
    return None


def load_overrides() -> dict:
    """User-editable {vehicle name: nation} corrections (DATA_DIR/nation_overrides.json)."""
    try:
        d = json.loads(OVERRIDES_FILE.read_text(encoding="utf-8"))
        return {str(k).strip().lower(): str(v) for k, v in d.items()} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def category_group(cat: str) -> str:
    return "air" if cat in ("Aircraft", "Helicopters") else cat


def make_uid(cat: str, nation: str, name: str) -> str:
    """Identité stable d'une entrée gszabi99 (garde le drapeau : B-17G [CN] ≠ B-17G [DE])."""
    n = _plain(_QUALIFIER_RE.sub("", name))
    return f"{category_group(cat)}|{_plain(nation)}|{n}"


def _digit_tokens(s: str) -> list[str]:
    return sorted(t for t in s.split() if any(c.isdigit() for c in t))


def match_score(a: str, b: str) -> float:
    """1.0 = identique. Le flou n'est autorisé que si les désignations chiffrées sont identiques
    (évite T-72 ↔ T-72A, F-16A ↔ F-16C…)."""
    A, B = name_variants(a), name_variants(b)
    if A & B:
        return 1.0
    best = 0.0
    for x in A:
        for y in B:
            if _digit_tokens(x) != _digit_tokens(y):
                continue
            best = max(best, difflib.SequenceMatcher(None, x, y).ratio())
    return best

