"""Group a batch into albums and map files onto a release's tracks."""
from pathlib import PurePosixPath

from ..duplicates import normalise
from .musicbrainz import DURATION_TOLERANCE, Release, Track


def album_key(rec: dict) -> tuple:
    t = rec.get("tags") or {}
    if t.get("album"):
        return ("album", normalise(t["album"]), normalise(t.get("album_artist") or t.get("artist")))
    return ("folder", str(PurePosixPath(rec["rel_path"]).parent))


def group_by_album(records: list[dict]) -> list[list[dict]]:
    groups: dict[tuple, list[dict]] = {}
    for r in records:
        groups.setdefault(album_key(r), []).append(r)
    return list(groups.values())


def _close(a: float | None, b: float | None) -> bool:
    return a is None or b is None or abs(a - b) <= DURATION_TOLERANCE


def map_tracks(records: list[dict], release: Release) -> dict[int, Track | None]:
    out: dict[int, Track | None] = {}
    for r in records:
        t = r.get("tags") or {}
        dur = (r.get("info") or {}).get("duration")
        match = None
        if t.get("track_no"):
            disc = t.get("disc_no") or 1
            match = next((x for x in release.tracks if x.disc == disc and x.position == t["track_no"]), None)
        if match is None and t.get("title"):
            match = next((x for x in release.tracks if normalise(x.title) == normalise(t["title"])), None)
        out[r["id"]] = match if match is not None and _close(match.length, dur) else None
    return out
