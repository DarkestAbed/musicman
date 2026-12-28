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
    name = sanitize(body.name)
    if not name:
        raise AppError("invalid_request", "Give the new folder a name", 422)
    rel = (PurePosixPath(body.path) / name).as_posix() if body.path else name
    new = deps.roots.resolve(body.root, rel)
    if new.exists():
        raise AppError("target_exists", f"{name} already exists here", 409, {"path": rel})
    new.mkdir()
    return {"root": body.root, "path": rel}


@router.get("/fs/space")
async def space(root: str, deps: DepsDep, path: str = ""):
    folder = copyout.destination(deps.roots, root, path)
    return {"free": shutil.disk_usage(folder).free}


async def _planned(body: copyout.CopyRequest, deps) -> tuple[list[copyout.PlannedTrack], int]:
    folder = copyout.destination(deps.roots, body.dest_root, body.dest_path)
    records = await copyout.expand(deps, body.selection)
    planned = await asyncio.to_thread(copyout.plan, deps.roots, records, body.dest_root, body.dest_path)
    return planned, shutil.disk_usage(folder).free


@router.post("/library/copy/preview")
async def preview(body: copyout.CopyRequest, deps: DepsDep):
    planned, free = await _planned(body, deps)
    return copyout.summary(planned, free)


MESSAGES = {"skip": "Already there", "older": "Older version on the drive; not replaced"}


def _copy_track(t: copyout.PlannedTrack) -> None:
    """Copy the track, then any sidecar not already there (blocking). Never overwrites."""
    fileops._copy_verified(t.src, t.dst)
    for side in fileops._sidecars(t.src):
        target = t.dst.with_suffix(side.suffix)
        if not target.exists():
            fileops._copy_verified(side, target)


@router.post("/library/copy")
async def copy(body: copyout.CopyRequest, deps: DepsDep):
    planned, free = await _planned(body, deps)
    needed = sum(t.size for t in planned if t.outcome == "copy")
    if needed > free:
        raise AppError("insufficient_space", f"Not enough space on the drive: {needed} bytes needed, {free} free",
                       507, {"needed": needed, "free": free})
    where = f"{body.dest_root}/{body.dest_path}".rstrip("/")
    counts = {"copy": 0, "skip": 0, "older": 0}

    async def handle(t: copyout.PlannedTrack) -> ItemResult:
        try:
            copyout.destination(deps.roots, body.dest_root, body.dest_path)
        except AppError as exc:
            raise AppError("destination_gone", "The drive is no longer available", 410, {"path": t.rel}) from exc
        if t.outcome in MESSAGES:
            counts[t.outcome] += 1
            return ItemResult(t.rec["id"], t.rel, MESSAGES[t.outcome])
        if t.outcome == "conflict":
            raise AppError("target_exists", f"Something else is already at {where}/{t.rel}; nothing was overwritten",
                           409, {"path": t.rel})
        try:
            await asyncio.to_thread(_copy_track, t)
        except AppError as exc:
            exc.detail = {**(exc.detail or {}), "path": t.rel}
            await record(deps.data, "copy", "failed", t.rec["id"], f"music/{t.rel}", f"{where}/{t.rel}", exc.message)
            raise
        await record(deps.data, "copy", "ok", t.rec["id"], f"music/{t.rel}", f"{where}/{t.rel}")
        counts["copy"] += 1
        return ItemResult(t.rec["id"], t.rel, "Copied")

    async def summary(done: int, failed: int) -> None:
        await record(deps.data, "copy", "failed" if failed else "ok", None, None,
                     f"copy to {where}: {counts['copy']} copied, {counts['skip']} skipped, "
                     f"{counts['older']} older, {failed} failed")
    return stream_batch(planned, handle, ident=lambda t: t.rec["id"], on_summary=summary)
