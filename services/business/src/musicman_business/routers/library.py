"""Move to library, remove (to removed/), restore."""
import asyncio
from typing import Literal

from fastapi import APIRouter
from musicman_common.errors import AppError
from pydantic import BaseModel

from .. import fileops, reorganise
from ..activity import record
from ..deps import Deps, DepsDep
from ..duplicates import ranked_members
from ..layout import detect_compilations, incoming_status, library_rel_path
from ..scanner import record_unreadable, require_file, scan_one
from ..streaming import ItemResult, stream_batch
from ..tags.io import AUDIO_EXTS
from ..tags.model import TagFields

router = APIRouter()


class FileIds(BaseModel):
    file_ids: list[int]


class Scope(BaseModel):
    album_artist: str | None = None
    album: str | None = None


async def find_record(deps: Deps, root: str, rel: str) -> dict | None:
    page = await deps.data.list_files(root=root, q=rel, limit=50)
    return next((f for f in page["items"] if f["rel_path"] == rel), None)


async def flag_clash(deps: Deps, rec: dict, root: str, rel: str) -> None:
    other = await find_record(deps, root, rel)
    if other is None:
        other = await deps.data.get_file((await scan_one(deps, root, rel)).file_id)
    await deps.data.add_group(ranked_members([rec, other]))
    await deps.data.patch_file(rec["id"], status="duplicate")


async def move_to_library(deps: Deps, rec: dict, compilation: bool) -> ItemResult:
    if rec["root"] != "incoming":
        raise AppError("not_in_incoming", "Only files in incoming can be moved to the library", 400,
                       {"path": rec["rel_path"]})
    src = await require_file(deps, rec)
    tags = TagFields(**rec["tags"])
    if compilation:
        tags.compilation = True
    try:
        rel = library_rel_path(tags, src.suffix)
    except AppError as exc:
        exc.detail = {**exc.detail, "path": rec["rel_path"]}
        raise
    dst = deps.roots.resolve("music", rel)
    if dst.exists():
        await flag_clash(deps, rec, "music", rel)
        raise AppError("duplicate", "A file already exists at that library path; see Duplicates", 409,
                       {"path": rec["rel_path"], "library_path": rel})
    twin = next((dst.with_suffix(ext) for ext in sorted(AUDIO_EXTS) if dst.with_suffix(ext).is_file()), None)
    if twin is not None:   # the same track in another format: one of them should win, not both stay
        twin_rel = twin.relative_to(deps.roots.path("music")).as_posix()
        await flag_clash(deps, rec, "music", twin_rel)
        raise AppError("duplicate", f"The library already has this track as {twin.name}; see Duplicates", 409,
                       {"path": rec["rel_path"], "library_path": twin_rel})
    try:
        await asyncio.to_thread(fileops.move, src, dst, same_mount=False)
    except AppError as exc:
        await record(deps.data, "move_to_library", "failed", rec["id"], f"incoming/{rec['rel_path']}",
                     f"music/{rel}", exc.message)
        raise
    await deps.data.patch_file(rec["id"], root="music", rel_path=rel, status="library")
    await record(deps.data, "move_to_library", "ok", rec["id"], f"incoming/{rec['rel_path']}", f"music/{rel}")
    fileops.prune_empty_dirs(src.parent, deps.roots.path("incoming"))
    return ItemResult(rec["id"], rec["rel_path"], f"Moved to {rel}")


@router.get("/library/albums")
async def library_albums(deps: DepsDep, album_artist: str | None = None):
    return await deps.data.albums(root="music", status="library", album_artist=album_artist)


@router.post("/library/move")
async def library_move(body: FileIds, deps: DepsDep):
    records = {}
    for fid in body.file_ids:
        try:
            records[fid] = await deps.data.get_file(fid)
        except AppError:
            records[fid] = None
    compilations = detect_compilations([r for r in records.values() if r])

    async def handle(fid: int) -> ItemResult:
        rec = records[fid] or await deps.data.get_file(fid)
        return await move_to_library(deps, rec, fid in compilations)
    return stream_batch(body.file_ids, handle)


async def remove_file(deps: Deps, rec: dict) -> ItemResult:
    if rec["root"] not in ("incoming", "music"):
        raise AppError("not_removable", "Only files in incoming or the library can be removed", 400,
                       {"path": rec["rel_path"]})
    src = await require_file(deps, rec)
    dst = fileops.removed_destination(deps.roots, rec["root"], rec["rel_path"])
    src_label = f"{rec['root']}/{rec['rel_path']}"
    try:
        await asyncio.to_thread(fileops.move, src, dst, same_mount=False)
    except AppError as exc:
        await record(deps.data, "remove", "failed", rec["id"], src_label, None, exc.message)
        raise
    rel = dst.relative_to(deps.roots.path("removed")).as_posix()
    await deps.data.patch_file(rec["id"], root="removed", rel_path=rel, status="removed",
                               original_root=rec["root"], original_rel_path=rec["rel_path"])
    await record(deps.data, "remove", "ok", rec["id"], src_label, f"removed/{rel}")
    fileops.prune_empty_dirs(src.parent, deps.roots.path(rec["root"]))
    return ItemResult(rec["id"], rec["rel_path"], "Moved to removed")


@router.post("/files/remove")
async def remove(body: FileIds, deps: DepsDep):
    async def handle(fid: int) -> ItemResult:
        return await remove_file(deps, await deps.data.get_file(fid))
    return stream_batch(body.file_ids, handle)


class RestoreBody(BaseModel):
    # what to do when something now sits at the original path: keep both, or send that file to removed
    on_conflict: Literal["rename", "replace"] | None = None


async def _clear_the_way(deps: Deps, root: str, rel: str) -> None:
    """Send whatever sits at root/rel to removed (indexing it first if it was never scanned)."""
    occupant = await find_record(deps, root, rel)
    if occupant is None:
        try:
            occupant = await deps.data.get_file((await scan_one(deps, root, rel)).file_id)
        except AppError as exc:  # unreadable audio still has to make way, and stays restorable
            occupant = await record_unreadable(deps, root, deps.roots.resolve(root, rel), rel, exc.message)
            if occupant is None:
                raise
    await remove_file(deps, occupant)


@router.post("/files/{file_id}/restore")
async def restore(file_id: int, deps: DepsDep, body: RestoreBody | None = None):
    rec = await deps.data.get_file(file_id)
    if rec["root"] != "removed" or not rec["original_root"]:
        raise AppError("not_removed", "That file isn't in removed", 400)
    src = await require_file(deps, rec)
    root, rel = rec["original_root"], rec["original_rel_path"]
    dst = deps.roots.resolve(root, rel)
    choice = body.on_conflict if body else None
    if dst.exists():
        if choice is None:
            free = fileops.free_name(dst).relative_to(deps.roots.path(root)).as_posix()
            raise AppError("restore_conflict", f"Something else is now at {root}/{rel}", 409,
                           {"path": f"{root}/{rel}", "rename_to": f"{root}/{free}"})
        if choice == "rename":
            dst = fileops.free_name(dst)
            rel = dst.relative_to(deps.roots.path(root)).as_posix()
        else:
            await _clear_the_way(deps, root, rel)
    label = f"{root}/{rel}"
    try:
        await asyncio.to_thread(fileops.move, src, dst, same_mount=False)
    except AppError as exc:
        await record(deps.data, "restore", "failed", file_id, f"removed/{rec['rel_path']}", label, exc.message)
        raise
    status = "library" if root == "music" else incoming_status(rec.get("tags") or {})
    out = await deps.data.patch_file(file_id, root=root, rel_path=rel,
                                     status=status, original_root=None, original_rel_path=None)
    await record(deps.data, "restore", "ok", file_id, f"removed/{rec['rel_path']}", label)
    fileops.prune_empty_dirs(src.parent, deps.roots.path("removed"))
    return out


@router.post("/library/reorganise/preview")
async def reorganise_preview(body: Scope, deps: DepsDep):
    return await reorganise.plan(deps, body.album_artist, body.album)


async def _park(deps: Deps, m: dict) -> None:
    """Rename a file in a cycle out of the way (visible, so a later run can finish it); its move uses the new name.

    If it is already gone from disk, its record is marked missing at that name, so the move into its place
    can go ahead; its own move then fails on its own row.
    """
    src = deps.roots.resolve("music", m["from"])
    spot = fileops.free_name(src.with_name(f"{src.stem} (moving){src.suffix}"))
    rel = spot.relative_to(deps.roots.path("music")).as_posix()
    try:
        await asyncio.to_thread(fileops.move, src, spot, same_mount=True)
    except AppError as exc:
        await record(deps.data, "reorganise", "failed", m["file_id"], f"music/{m['from']}", f"music/{rel}",
                     exc.message)
        if exc.kind != "file_missing":
            raise
        await deps.data.patch_file(m["file_id"], rel_path=rel, status="missing")
    else:
        await deps.data.patch_file(m["file_id"], rel_path=rel)
        await record(deps.data, "reorganise", "ok", m["file_id"], f"music/{m['from']}", f"music/{rel}")
    m["from"] = rel


def _work(p: dict) -> list[tuple[str, dict, dict | None]]:
    """Moves in order, each with the parked file (if any) that has to leave its place first."""
    parks = {m["from"]: m for m in p["moves"] if m["park"]}
    return ([("move", m, parks.pop(m["to"], None)) for m in p["moves"]]
            + [("collision", c, None) for c in p["collisions"]])


@router.post("/library/reorganise")
async def reorganise_run(body: Scope, deps: DepsDep):
    p = await reorganise.plan(deps, body.album_artist, body.album)
    work = _work(p)

    async def handle(item) -> ItemResult:
        kind, m, parked = item
        if parked is not None:
            try:
                await _park(deps, parked)
            except AppError as exc:
                exc.detail = {**(exc.detail or {}), "path": m["from"]}
                raise
        rec = await deps.data.get_file(m["file_id"])
        if kind == "collision":
            await flag_clash(deps, rec, "music", m["to"])
            await deps.data.patch_file(rec["id"], status="library")
            raise AppError("duplicate", f"{m['to']} is already taken; see Duplicates", 409, {"path": m["path"]})
        src = await require_file(deps, rec)
        dst = deps.roots.resolve("music", m["to"])
        try:
            await asyncio.to_thread(fileops.move, src, dst, same_mount=True)
        except AppError as exc:
            await record(deps.data, "reorganise", "failed", rec["id"], f"music/{m['from']}", f"music/{m['to']}",
                         exc.message)
            raise
        await deps.data.patch_file(rec["id"], rel_path=m["to"])
        await record(deps.data, "reorganise", "ok", rec["id"], f"music/{m['from']}", f"music/{m['to']}")
        fileops.prune_empty_dirs(src.parent, deps.roots.path("music"))
        return ItemResult(rec["id"], m["from"], f"Moved to {m['to']}")
    return stream_batch(work, handle, ident=lambda it: it[1]["file_id"])
