"""Copy library music to a drive or copy target: destinations, selection, plan.

musicman knows nothing about devices: the owner picks the destination folder, and files land there in
the library layout. Nothing on a destination is ever deleted or overwritten.
"""
import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from musicman_common.errors import AppError
from pydantic import BaseModel

from .deps import Deps
from .paths import Roots

MTIME_SLACK = 2.0   # FAT stores modification times to 2 s
Outcome = Literal["copy", "skip", "older", "conflict", "missing", "refused"]


class AlbumRef(BaseModel):
    album_artist: str
    album: str


class Query(BaseModel):
    q: str | None = None
    album_artist: str | None = None
    album: str | None = None


class Selection(BaseModel):
    file_ids: list[int] = []
    albums: list[AlbumRef] = []
    album_artists: list[str] = []
    query: Query | None = None


class CopyRequest(BaseModel):
    selection: Selection
    dest_root: str
    dest_path: str = ""


@dataclass
class PlannedTrack:
    rec: dict
    src: Path
    dst: Path
    rel: str
    outcome: Outcome
    size: int
    extra: int = 0                   # sidecars the drive doesn't have yet
    error: AppError | None = None    # why a refused track can't be copied


def is_copy_root(root: str) -> bool:
    return root == "media" or root.startswith("target:")


def on_a_drive(folder: Path, media_root: Path) -> bool:
    """True when folder sits on another filesystem than the media root, i.e. on a mounted drive."""
    return folder.stat().st_dev != media_root.stat().st_dev


def destination(roots: Roots, root: str, path: str) -> Path:
    """The folder to copy into, after every check: copy root, exists, on a drive (media), writable."""
    if not is_copy_root(root):
        raise AppError("not_a_copy_destination", "Music can only be copied to removable media or a copy target",
                       400, {"root": root})
    folder = roots.resolve(root, path)
    if not folder.is_dir():
        raise AppError("not_found", "That folder doesn't exist", 404, {"root": root, "path": path})
    if root == "media" and not on_a_drive(folder, roots.path("media")):
        raise AppError("not_on_a_drive", "That folder isn't on a plugged-in drive. Open the drive's folder "
                       "(nothing is copied onto the server's own disk).", 400, {"root": root, "path": path})
    if not os.access(folder, os.W_OK):
        raise AppError("not_writable", "musicman can't write to that folder", 403, {"root": root, "path": path})
    return folder


def _is_library(rec: dict) -> bool:
    return rec.get("root") == "music" and rec.get("status") == "library"


async def expand(deps: Deps, sel: Selection) -> list[dict]:
    """Every library track the selection names, once each, by library path."""
    found: dict[int, dict] = {}

    async def add_all(**filters) -> None:
        for rec in await deps.data.all_files(root="music", status="library", **filters):
            found[rec["id"]] = rec
    for name in sel.album_artists:
        await add_all(album_artist=name)
    for a in sel.albums:
        await add_all(album_artist=a.album_artist, album=a.album)
    if sel.query is not None:
        await add_all(**{k: v for k, v in sel.query.model_dump().items() if v})
    for fid in sel.file_ids:
        if fid in found:
            continue
        try:
            rec = await deps.data.get_file(fid)
        except AppError as exc:
            if exc.kind != "not_found":
                raise
            continue
        if _is_library(rec):
            found[fid] = rec
    return sorted((r for r in found.values() if _is_library(r)), key=lambda r: r["rel_path"])


def outcome_for(src: Path, dst: Path) -> Outcome:
    if not dst.exists() and not dst.is_symlink():
        return "copy"
    if not dst.is_file() or dst.is_symlink():
        return "conflict"
    s, d = src.stat(), dst.stat()
    if s.st_size == d.st_size and abs(s.st_mtime - d.st_mtime) <= MTIME_SLACK:
        return "skip"
    if d.st_mtime < s.st_mtime - MTIME_SLACK:
        return "older"
    return "conflict"


def plan(roots: Roots, records: list[dict], dest_root: str, dest_path: str) -> list[PlannedTrack]:
    """What would happen to each track (blocking: call in a thread). Writes nothing."""
    out = []
    for rec in records:
        rel = rec["rel_path"]
        try:
            src = roots.resolve("music", rel)
            dst = roots.resolve(dest_root, (PurePosixPath(dest_path) / rel).as_posix() if dest_path else rel)
        except AppError as exc:   # e.g. a link pointing outside the library: this track only
            exc.detail = {**(exc.detail if isinstance(exc.detail, dict) else {}), "path": rel}
            out.append(PlannedTrack(rec, Path(rel), Path(rel), rel, "refused", 0, error=exc))
            continue
        if not src.is_file():
            out.append(PlannedTrack(rec, src, dst, rel, "missing", 0))
            continue
        outcome = outcome_for(src, dst)
        extra = 0 if outcome == "conflict" else sum(
            side.stat().st_size for side in _sidecars(src) if not dst.with_suffix(side.suffix).exists())
        out.append(PlannedTrack(rec, src, dst, rel, outcome, src.stat().st_size, extra))
    return out


def _sidecars(src: Path) -> list[Path]:
    from .fileops import _sidecars as sidecars
    return sidecars(src)


def needed(planned: list[PlannedTrack]) -> int:
    """Bytes the copy will write: new tracks plus sidecars the drive doesn't have."""
    return sum((t.size if t.outcome == "copy" else 0) + t.extra for t in planned)


def human(n: int) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB"


def make_dirs(folder: Path, target_dir: Path, dev: int | None) -> None:
    """Create target_dir one level at a time below the chosen folder, never the folder itself.

    If the drive was unplugged, its folder is gone (or is now on the server's disk: another st_dev), and
    nothing is created there.
    """
    gone = AppError("destination_gone", "The drive is no longer available", 410,
                    {"path": target_dir.relative_to(folder).as_posix()})
    try:
        if not folder.is_dir():
            raise gone
        cur = folder
        for part in target_dir.relative_to(folder).parts:
            cur = cur / part
            try:
                cur.mkdir()
            except FileExistsError:
                pass
        if dev is not None and target_dir.stat().st_dev != dev:
            raise gone
    except OSError as exc:
        raise gone from exc


def summary(planned: list[PlannedTrack], free: int) -> dict:
    count = {o: sum(1 for t in planned if t.outcome == o)
             for o in ("copy", "skip", "older", "conflict", "missing", "refused")}
    return {"tracks": len(planned), "bytes_total": sum(t.size for t in planned),
            "bytes_to_copy": needed(planned),
            "skipped": count["skip"], "older": count["older"], "conflicts": count["conflict"],
            "missing": count["missing"], "refused": count["refused"], "free": free}
