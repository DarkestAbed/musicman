"""Library layout: <Album Artist>/<Album>/<NN> - <Title>.<ext> (multi-disc: <D>-<NN> - <Title>.<ext>)."""
import re
from collections import defaultdict

from musicman_common.errors import AppError

from .tags.model import TagFields

VARIOUS = "Various Artists"
MAX_COMPONENT_BYTES = 200
_ILLEGAL = re.compile(r'[/\\:*?"<>|\x00-\x1f\x7f]')


def _truncate_utf8(s: str, limit: int) -> str:
    b = s.encode("utf-8")
    if len(b) <= limit:
        return s
    return b[:limit].decode("utf-8", "ignore")


def sanitize(component: str, limit: int = MAX_COMPONENT_BYTES) -> str:
    s = _ILLEGAL.sub("_", component or "")
    s = s.strip().strip(". ").strip()  # no leading dot: scans skip hidden folders and files
    s = _truncate_utf8(s, limit).rstrip(". ").strip()
    return s or "_"


def album_artist_for(t: TagFields) -> str | None:
    if t.album_artist:
        return t.album_artist
    if t.compilation:
        return VARIOUS
    return t.artist


def missing_required(t: TagFields) -> list[str]:
    missing = []
    if not t.title:
        missing.append("title")
    if not album_artist_for(t):
        missing.append("album_artist_or_artist")
    if not t.album:
        missing.append("album")
    if t.track_no is None:
        missing.append("track_no")
    return missing


def incoming_status(tags: dict) -> str:
    """An incoming file is ready when it has every tag the library path needs; otherwise it needs review."""
    return "needs_review" if missing_required(TagFields(**tags)) else "ready"


def library_rel_path(t: TagFields, ext: str) -> str:
    missing = missing_required(t)
    if missing:
        raise AppError("missing_tags", "Missing tags needed for the library: " + ", ".join(missing), 422,
                       {"missing": missing})
    width = 3 if (t.track_total or 0) >= 100 else 2
    number = f"{t.track_no:0{width}d}"
    if t.disc_total and t.disc_total > 1 and t.disc_no:
        number = f"{t.disc_no}-{number}"
    ext = ext.lower()
    name = f"{sanitize(number + ' - ' + t.title, MAX_COMPONENT_BYTES - len(ext.encode()))}{ext}"
    return f"{sanitize(album_artist_for(t))}/{sanitize(t.album)}/{name}"


def detect_compilations(records: list[dict]) -> set[int]:
    """Albums with no album artist whose tracks have two or more different artists.

    An album is its title within one folder, so two unrelated "Greatest Hits" never merge.
    """
    by_album: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in records:
        tags = r.get("tags") or {}
        if tags.get("album") and not tags.get("album_artist"):
            folder = r.get("rel_path", "").rpartition("/")[0]
            by_album[(tags["album"].casefold(), folder)].append(r)
    out: set[int] = set()
    for recs in by_album.values():
        if len({(r["tags"].get("artist") or "").casefold() for r in recs}) >= 2:
            out.update(r["id"] for r in recs)
    return out
