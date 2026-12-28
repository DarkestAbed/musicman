"""Copy library music to a drive: destination folders, free space, preview and the streamed copy."""
import asyncio
import shutil
from pathlib import PurePosixPath

from fastapi import APIRouter
from musicman_common.errors import AppError
from pydantic import BaseModel

from .. import copyout
from ..deps import DepsDep
from ..layout import sanitize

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
