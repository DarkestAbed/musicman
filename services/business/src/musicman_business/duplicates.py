"""Duplicate detection: same recording (MusicBrainz ID or AcoustID) or same normalised tags, and lengths
within 3 seconds."""
import re

from .tags.model import TagFields

DURATION_TOLERANCE = 3.0
INACTIVE = {"missing", "removed"}
_FEAT = re.compile(r"\s*[\(\[]\s*(feat\.?|ft\.?|featuring)\b[^\)\]]*[\)\]]|\s+(feat\.?|ft\.?|featuring)\s.*$",
                   re.IGNORECASE)
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def normalise(s: str | None) -> str:
    if not s:
        return ""
    s = _FEAT.sub("", s.casefold())
    s = _PUNCT.sub(" ", s)
    return " ".join(s.split())


def _duration(r: dict) -> float:
    return float((r.get("info") or {}).get("duration") or 0)


def same_track(a: dict, b: dict) -> bool:
    if abs(_duration(a) - _duration(b)) > DURATION_TOLERANCE:
        return False
    ta, tb = a.get("tags") or {}, b.get("tags") or {}
    ma, mb = ta.get("mb_recording_id"), tb.get("mb_recording_id")
    if ma and mb:
        return ma == mb
    if a.get("acoustid_id") and a.get("acoustid_id") == b.get("acoustid_id"):
        return True
    keys = []
    for t in (ta, tb):
        k = (normalise(t.get("title")), normalise(t.get("artist") or t.get("album_artist")), normalise(t.get("album")))
        if not all(k):
            return False
        keys.append(k)
    return keys[0] == keys[1]


def find_duplicates(candidates: list[dict], pool: list[dict]) -> list[list[dict]]:
    """Groups (each with at least one candidate) of records that are the same track."""
    everyone = {r["id"]: r for r in [*pool, *candidates] if r.get("status") not in INACTIVE}
    parent = {i: i for i in everyone}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    cand_ids = [r["id"] for r in candidates if r["id"] in everyone]
    for cid in cand_ids:
        for oid, other in everyone.items():
            if oid != cid and same_track(everyone[cid], other):
                parent[find(oid)] = find(cid)
    groups: dict[int, list[dict]] = {}
    for i, r in everyone.items():
        groups.setdefault(find(i), []).append(r)
    cand_set = set(cand_ids)
    return [sorted(g, key=lambda r: r["id"]) for g in groups.values()
            if len(g) > 1 and any(r["id"] in cand_set for r in g)]


def merge_fields(winner: TagFields, losers: list[TagFields]) -> dict:
    """Fields empty in the winner that a loser has (losers in quality order: first one wins)."""
    out: dict = {}
    for name in TagFields.model_fields:
        if name in ("artists", "compilation"):
            continue
        if getattr(winner, name) not in (None, ""):
            continue
        for lo in losers:
            v = getattr(lo, name)
            if v not in (None, ""):
                out[name] = v
                break
    return out
