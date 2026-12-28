"""Duplicate detection: same recording (MusicBrainz ID or AcoustID) or same normalised tags, and lengths
within 3 seconds."""
import re

from .quality import quality_key, winner_reason
from .tags.model import AudioInfo, TagFields

DURATION_TOLERANCE = 3.0
INACTIVE = {"missing", "removed", "error"}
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


def _keys(r: dict) -> list[tuple]:
    """Index keys: two records can only be the same track if they share one of these."""
    t = r.get("tags") or {}
    out = []
    if t.get("mb_recording_id"):
        out.append(("mb", t["mb_recording_id"]))
    if r.get("acoustid_id"):
        out.append(("acoustid", r["acoustid_id"]))
    k = (normalise(t.get("title")), normalise(t.get("artist") or t.get("album_artist")), normalise(t.get("album")))
    if all(k):
        out.append(("tags", *k))
    return out


def find_duplicates(candidates: list[dict], pool: list[dict]) -> list[list[dict]]:
    """Groups (each with at least one candidate) of records that are the same track.

    Blocking work (tens of thousands of records): call in a thread. Records are indexed by recording ID,
    AcoustID and normalised tags, so only records sharing a key are compared.
    """
    everyone = {r["id"]: r for r in [*pool, *candidates] if r.get("status") not in INACTIVE}
    parent = {i: i for i in everyone}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    index: dict[tuple, list[int]] = {}
    for i, r in everyone.items():
        for k in _keys(r):
            index.setdefault(k, []).append(i)
    cand_ids = [r["id"] for r in candidates if r["id"] in everyone]
    for cid in cand_ids:
        others = {oid for k in _keys(everyone[cid]) for oid in index.get(k, ())}
        for oid in others:
            if oid != cid and same_track(everyone[cid], everyone[oid]):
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


def candidate(r: dict) -> tuple[AudioInfo, TagFields, bool]:
    info = AudioInfo(**r["info"]) if r.get("info") else AudioInfo(format="", codec="", lossless=False)
    return info, TagFields(**(r.get("tags") or {})), info.has_cover


def rank(group: list[dict]) -> list[dict]:
    return sorted(group, key=lambda r: quality_key(*candidate(r)), reverse=True)


def ranked_members(group: list[dict]) -> list[dict]:
    """Group members for the data service, best first, with the suggested winner and why."""
    ranked = rank(group)
    members = [{"file_id": ranked[0]["id"], "suggested_winner": True,
                "reason": winner_reason(candidate(ranked[0]), candidate(ranked[1]))}]
    return members + [{"file_id": r["id"], "suggested_winner": False, "reason": ""} for r in ranked[1:]]


def merge_preview(member: dict, others: list[dict]) -> list[str]:
    """What keeping this member with "copy missing tags" would add to it (from the scanned tags)."""
    _, tags, has_cover = candidate(member)
    ranked = rank(others)
    out = list(merge_fields(tags, [candidate(o)[1] for o in ranked]))
    if not has_cover and any(candidate(o)[2] for o in ranked):
        out.append("cover")
    return out
