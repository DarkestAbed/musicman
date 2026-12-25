"""Offline cleanup suggestions. Only returns fields that would change."""
import re

from .model import TagFields

SMALL_WORDS = {"a", "an", "the", "and", "but", "or", "nor", "for", "of", "on", "in", "at", "to", "by", "vs",
               "feat", "feat.", "ft", "ft."}
CASE_FIELDS = ("title", "artist", "album_artist", "album")
TRIM_FIELDS = ("title", "artist", "album_artist", "album", "genre", "composer", "date", "comment")


def _title_case(s: str) -> str:
    words = s.split(" ")
    out = []
    for i, w in enumerate(words):
        lw = w.lower()
        if i > 0 and lw in SMALL_WORDS:
            out.append(lw)
        elif lw == "i":
            out.append("I")
        else:
            out.append(lw[:1].upper() + lw[1:])
    return " ".join(out)


def _needs_case_fix(s: str, field: str) -> bool:
    letters = [c for c in s if c.isalpha()]
    if len(letters) < 2:
        return False
    # Short all-caps artist names are usually real (ABBA, AC/DC); titles and albums aren't.
    caps_min = 5 if field in ("artist", "album_artist") else 2
    return (s == s.upper() and len(letters) >= caps_min) or s == s.lower()


def cleanup_suggestions(t: TagFields) -> dict:
    out: dict = {}
    values = t.model_dump()
    for field in TRIM_FIELDS:
        v = values.get(field)
        if isinstance(v, str):
            fixed = re.sub(r"\s{2,}", " ", v).strip()
            if fixed != v:
                values[field] = out[field] = fixed
    for field in CASE_FIELDS:
        v = values.get(field)
        if isinstance(v, str) and _needs_case_fix(v, field):
            fixed = _title_case(v)
            if fixed != v:
                values[field] = out[field] = fixed
    if not values.get("album_artist") and values.get("artist") and not t.compilation:
        out["album_artist"] = values["artist"]
    return out
