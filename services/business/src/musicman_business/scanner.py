"""Scan incoming/ or Music/: read only new or changed files (by size + mtime)."""
import asyncio
import os
from pathlib import Path

from musicman_common.errors import AppError

from .deps import Deps
from .layout import incoming_status
from .metrics import FILES_SCANNED
from .streaming import ItemResult
from .tags.info import read_info
from .tags.io import AUDIO_EXTS, TMP_SUFFIX, read_tags

SCANNABLE = ("incoming", "music")


def _encodable(rel: str) -> bool:
    try:
        rel.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def shown_name(rel: str) -> str:
    """A filename that isn't valid UTF-8, made printable for messages."""
    return rel.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def walk_audio(base: Path, bad: list[str] | None = None) -> dict[str, tuple[int, float]]:
    """Audio files under base by relative path. Names that aren't valid UTF-8 go to `bad` instead."""
    found: dict[str, tuple[int, float]] = {}
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for name in filenames:
            if name.endswith(TMP_SUFFIX) or name.startswith("."):
                continue
            if Path(name).suffix.lower() not in AUDIO_EXTS:
                continue
            p = Path(dirpath) / name
            try:
                st = p.stat()
            except OSError:
                continue
            rel = p.relative_to(base).as_posix()
            if not _encodable(rel):
                if bad is not None:
                    bad.append(shown_name(rel))
                continue
            found[rel] = (st.st_size, st.st_mtime)
    return found


def file_snapshot(path: Path) -> dict:
    """Everything the DB stores about a file on disk (blocking: call in a thread)."""
    st = path.stat()
    info = read_info(path)
    tags = read_tags(path)
    return {"size": st.st_size, "mtime": st.st_mtime, "info": info.model_dump(),
            "tags": tags.model_dump(exclude_defaults=True)}


async def plan_scan(deps: Deps, root: str, bad: list[str] | None = None) -> list[str]:
    """Reconcile the DB with disk and return the paths that need reading (unusable names go to `bad`)."""
    base = deps.roots.path(root)
    on_disk = await asyncio.to_thread(walk_audio, base, bad)
    known = await deps.data.index(root)
    await deps.data.reconcile(root, list(on_disk))
    return sorted(rel for rel, (size, mtime) in on_disk.items()
                  if known.get(rel) is None or known[rel][0] != size or known[rel][1] != mtime)


async def scan_one(deps: Deps, root: str, rel: str) -> ItemResult:
    path = deps.roots.resolve(root, rel)
    try:
        snap = await asyncio.to_thread(file_snapshot, path)
    except AppError as exc:
        exc.detail = {**(exc.detail or {}), "path": rel}
        if root == "incoming" and exc.kind in ("unreadable", "unsupported_format"):
            await record_unreadable(deps, root, path, rel, exc.message)
        raise
    FILES_SCANNED.labels(root).inc()
    status = "library" if root == "music" else incoming_status(snap["tags"])
    rec = (await deps.data.upsert_files([{"root": root, "rel_path": rel, "status": status, **snap}]))[0]
    return ItemResult(rec["id"], rel, "Read")


async def record_unreadable(deps: Deps, root: str, path: Path, rel: str, reason: str) -> dict | None:
    """Index an unreadable file with status error and the reason (Incoming shows it; it can still be removed)."""
    try:
        st = path.stat()
    except OSError:
        return None
    return (await deps.data.upsert_files([{"root": root, "rel_path": rel, "status": "error", "size": st.st_size,
                                           "mtime": st.st_mtime, "info": {"error": reason}, "tags": {}}]))[0]


async def require_file(deps: Deps, rec: dict) -> Path:
    path = deps.roots.resolve(rec["root"], rec["rel_path"])
    if not path.is_file():
        try:
            now = await deps.data.get_file(rec["id"])
        except AppError:
            now = rec
        if (now["root"], now["rel_path"]) != (rec["root"], rec["rel_path"]):
            raise AppError("moved_meanwhile", f"Another task moved this file to {now['root']}/{now['rel_path']} "
                           "while this one was running; nothing was lost. Run this again on it if needed.", 409,
                           {"path": rec["rel_path"], "file_id": rec["id"]})
        await deps.data.patch_file(rec["id"], status="missing")
        raise AppError("file_missing", "File no longer exists on disk", 404,
                       {"path": rec["rel_path"], "file_id": rec["id"]})
    return path


async def bad_name(rel: str) -> ItemResult:
    raise AppError("bad_filename", "This filename isn't valid UTF-8; rename the file and scan again", 422,
                   {"path": rel})
