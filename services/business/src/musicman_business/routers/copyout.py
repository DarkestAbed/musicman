"""Copy library music to a drive: destination folders, free space, preview and the streamed copy."""
import asyncio
import shutil
from pathlib import PurePosixPath

from fastapi import APIRouter
from musicman_common.errors import AppError
from pydantic import BaseModel

from .. import copyout, fileops
from ..activity import record
from ..deps import DepsDep
from ..layout import sanitize
from ..streaming import ItemResult, stream_batch

router = APIRouter()


class MkdirBody(BaseModel):
    root: str
    path: str = ""
    name: str


@router.post("/fs/mkdir")
async def mkdir(body: MkdirBody, deps: DepsDep):
    copyout.destination(deps.roots, body.root, body.path)
    if not body.name.strip():
        raise AppError("invalid_request", "Give the new folder a name", 422)
    name = sanitize(body.name)
    rel = (PurePosixPath(body.path) / name).as_posix() if body.path else name
    new = deps.roots.resolve(body.root, rel)
    if new.exists():
        raise AppError("target_exists", f"{name} already exists here", 409, {"path": rel})
    try:
        new.mkdir()
    except OSError as exc:
        status = 403 if isinstance(exc, PermissionError) else 500
        raise AppError("mkdir_failed", f"Couldn't create {name}: {exc.strerror or exc}", status,
                       {"path": rel}) from exc
    return {"root": body.root, "path": rel}


@router.get("/fs/space")
async def space(root: str, deps: DepsDep, path: str = ""):
    folder = copyout.destination(deps.roots, root, path)
    return {"free": shutil.disk_usage(folder).free}


async def _planned(body: copyout.CopyRequest, deps) -> tuple[list[copyout.PlannedTrack], int, int]:
    """(tracks, free bytes, the chosen folder's filesystem id)."""
    folder = copyout.destination(deps.roots, body.dest_root, body.dest_path)
    records = await copyout.expand(deps, body.selection)
    planned = await asyncio.to_thread(copyout.plan, deps.roots, records, body.dest_root, body.dest_path)
    return planned, shutil.disk_usage(folder).free, folder.stat().st_dev


@router.post("/library/copy/preview")
async def preview(body: copyout.CopyRequest, deps: DepsDep):
    planned, free, _ = await _planned(body, deps)
    return copyout.summary(planned, free)


MESSAGES = {"copy": "Copied", "skip": "Already there", "older": "Older version on the drive; not replaced"}


def _add_sidecars(t: copyout.PlannedTrack) -> tuple[list[str], list[tuple[str, AppError]]]:
    """Copy each sidecar the drive doesn't have yet (blocking). Never overwrites. Returns (added, failed)."""
    added: list[str] = []
    failed: list[tuple[str, AppError]] = []
    for side in fileops._sidecars(t.src):
        target = t.dst.with_suffix(side.suffix)
        try:
            if target.exists() or target.is_symlink():
                continue
            fileops._copy_verified(side, target)
            added.append(side.name)
        except AppError as exc:
            failed.append((side.name, exc))
        except OSError as exc:
            failed.append((side.name, AppError("move_failed", f"Couldn't copy {side.name}: {exc.strerror or exc}",
                                               500)))
    return added, failed


@router.post("/library/copy")
async def copy(body: copyout.CopyRequest, deps: DepsDep):
    planned, free, dev = await _planned(body, deps)
    needed = copyout.needed(planned)
    if needed > free:
        raise AppError("insufficient_space", f"Not enough space on the drive: {copyout.human(needed)} needed, "
                       f"{copyout.human(free)} free", 507, {"needed": needed, "free": free})
    where = f"{body.dest_root}/{body.dest_path}".rstrip("/")
    counts = {"copy": 0, "skip": 0, "older": 0}
    older: list[str] = []

    async def handle(t: copyout.PlannedTrack) -> ItemResult:
        src, dst = f"music/{t.rel}", f"{where}/{t.rel}"
        try:
            folder = copyout.destination(deps.roots, body.dest_root, body.dest_path)
        except (AppError, OSError) as exc:
            raise AppError("destination_gone", "The drive is no longer available", 410, {"path": t.rel}) from exc
        if t.outcome == "refused":
            await record(deps.data, "copy", "failed", t.rec["id"], src, dst, t.error.message)
            raise t.error
        if t.outcome == "missing":
            msg = f"{t.src.name} is in the library list but no longer on disk; rescan the library"
            await record(deps.data, "copy", "failed", t.rec["id"], src, dst, msg)
            raise AppError("file_missing", msg, 404, {"path": t.rel})
        if t.outcome == "conflict":
            raise AppError("target_exists", f"Something else is already at {dst}; nothing was overwritten",
                           409, {"path": t.rel})
        try:
            await asyncio.to_thread(copyout.make_dirs, folder, t.dst.parent, dev)
        except AppError as exc:
            exc.detail = {"path": t.rel}
            raise
        if t.outcome == "copy":
            try:
                await asyncio.to_thread(fileops._copy_verified, t.src, t.dst)
            except AppError as exc:
                exc.detail = {**(exc.detail or {}), "path": t.rel}
                await record(deps.data, "copy", "failed", t.rec["id"], src, dst, exc.message)
                raise
            await record(deps.data, "copy", "ok", t.rec["id"], src, dst)
        counts[t.outcome] += 1
        if t.outcome == "older":
            older.append(t.rel)
        added, failed = await asyncio.to_thread(_add_sidecars, t)
        for name, exc in failed:
            side_rel = str(PurePosixPath(t.rel).with_name(name))
            await record(deps.data, "copy", "failed", t.rec["id"], f"music/{side_rel}", f"{where}/{side_rel}",
                         exc.message)
        msg = MESSAGES[t.outcome]
        if failed:
            names = ", ".join(n for n, _ in failed)
            raise AppError("sidecar_failed", f"{msg}, but not {names} ({failed[0][1].message})", 500,
                           {"path": t.rel})
        if added and t.outcome != "copy":
            msg += f"; added {', '.join(added)}"
        return ItemResult(t.rec["id"], t.rel, msg)

    async def summary(done: int, failed: int) -> dict:
        await record(deps.data, "copy", "failed" if failed else "ok", None, None,
                     f"copy to {where}: {counts['copy']} copied, {counts['skip']} skipped, "
                     f"{counts['older']} older, {failed} failed")
        return {"copied": counts["copy"], "skipped": counts["skip"], "older": older}
    return stream_batch(planned, handle, ident=lambda t: t.rec["id"], on_summary=summary)
