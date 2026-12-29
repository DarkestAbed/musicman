"""File manager: browse configured folders, move and copy, upload into incoming."""
import asyncio
import os
from datetime import date
from pathlib import Path, PurePosixPath

from fastapi import APIRouter, UploadFile
from musicman_common.errors import AppError
from pydantic import BaseModel

from .. import fileops
from ..activity import record
from ..deps import Deps, DepsDep
from ..durable import fsync_dir
from ..layout import MAX_COMPONENT_BYTES, incoming_status, sanitize
from ..scanner import scan_one
from ..streaming import ItemResult, stream_batch
from ..tags.io import AUDIO_EXTS, TMP_SUFFIX, tmp_path_for

router = APIRouter()
LABELS = {"incoming": "Incoming", "music": "Music library", "removed": "Removed", "media": "Removable media"}
DB_ROOTS = {"incoming": "new", "music": "library"}


class Item(BaseModel):
    root: str
    path: str


class MoveBody(BaseModel):
    root: str
    path: str
    to_root: str
    to_path: str = ""


class CopyBody(BaseModel):
    items: list[Item]
    to_root: str
    to_path: str = ""


def _label(name: str) -> str:
    return LABELS.get(name) or f"Copy target: {name.removeprefix('target:')}"


@router.get("/fs/roots")
async def roots(deps: DepsDep):
    import os
    out = []
    for name in deps.roots.names():
        p = deps.roots.path(name)
        out.append({"name": name, "label": _label(name), "writable": p.is_dir() and os.access(p, os.W_OK)})
    return out


@router.get("/fs/list")
async def list_dir(root: str, deps: DepsDep, path: str = ""):
    d = deps.roots.resolve(root, path)
    if not d.is_dir():
        raise AppError("not_found", "That folder doesn't exist", 404, {"path": path})
    dirs, files = [], []
    for p in sorted(d.iterdir(), key=lambda x: x.name.casefold()):
        if p.name.startswith(".") or p.name.endswith(TMP_SUFFIX):
            continue
        if p.is_dir():
            dirs.append(p.name)
        elif p.is_file():
            st = p.stat()
            files.append({"name": p.name, "size": st.st_size, "mtime": st.st_mtime})
    return {"root": root, "path": path, "dirs": dirs, "files": files}


def _check_dest(to_root: str) -> None:
    if to_root == "removed":
        raise AppError("use_remove", "Use Remove to send files to removed, so they can be restored", 400)


async def _sync_records(deps: Deps, root: str, rel: str, to_root: str, to_rel: str) -> None:
    """Keep DB records in step after a file or folder moved."""
    if root not in DB_ROOTS:
        if to_root in DB_ROOTS:
            target = deps.roots.resolve(to_root, to_rel)
            paths = [target] if target.is_file() else [p for p in target.rglob("*") if p.is_file()]
            for p in paths:
                if p.suffix.lower() in AUDIO_EXTS:
                    await scan_one(deps, to_root, p.relative_to(deps.roots.path(to_root)).as_posix())
        return
    prefix = rel.rstrip("/") + "/"
    for f in await deps.data.all_files(root=root):
        if f["rel_path"] == rel or f["rel_path"].startswith(prefix):
            new_rel = to_rel + f["rel_path"][len(rel):]
            if to_root in DB_ROOTS:
                status = incoming_status(f.get("tags") or {}) if to_root == "incoming" else DB_ROOTS[to_root]
                await deps.data.patch_file(f["id"], root=to_root, rel_path=new_rel, status=status)
            else:
                await deps.data.patch_file(f["id"], status="missing")


async def _move_item(deps: Deps, root: str, path: str, to_root: str, to_path: str) -> str:
    """Move one file or folder; returns its new path inside to_root."""
    _check_dest(to_root)
    if root == "removed":
        raise AppError("use_restore", "Use Restore to bring files back from removed", 400, {"path": path})
    src = deps.roots.resolve(root, path)
    if not path:
        raise AppError("invalid_request", "Can't move a whole top-level folder", 400)
    name = PurePosixPath(path).name
    to_rel = str(PurePosixPath(to_path) / name) if to_path else name
    dst = deps.roots.resolve(to_root, to_rel)
    same = deps.roots.same_mount(root, to_root)
    label_src, label_dst = f"{root}/{path}", f"{to_root}/{to_rel}"
    try:
        if src.is_dir():
            if not same:
                await asyncio.to_thread(fileops.copy, src, dst)
                await asyncio.to_thread(_remove_copied_tree, src, dst)
            else:
                await asyncio.to_thread(fileops.move, src, dst, same_mount=True)
        else:
            await asyncio.to_thread(fileops.move, src, dst, same_mount=same)
    except AppError as exc:
        exc.detail = {**(exc.detail or {}), "path": path}
        await record(deps.data, "fs_move", "failed", None, label_src, label_dst, exc.message)
        raise
    await _sync_records(deps, root, path, to_root, to_rel)
    await record(deps.data, "fs_move", "ok", None, label_src, label_dst)
    fileops.prune_empty_dirs(src.parent, deps.roots.path(root))
    return to_rel


@router.post("/fs/move")
async def move(body: MoveBody, deps: DepsDep):
    to_rel = await _move_item(deps, body.root, body.path, body.to_root, body.to_path)
    return {"ok": True, "to_root": body.to_root, "to_path": to_rel}


class MoveBatchBody(BaseModel):
    items: list[Item]
    to_root: str
    to_path: str = ""


def _units(deps: Deps, body: MoveBatchBody, folders: list[tuple[str, Path]]) -> list[tuple]:
    """One unit per row: a whole item, or each file of a folder moving to another disk (so progress shows)."""
    units: list[tuple] = []
    for it in body.items:
        try:
            src = deps.roots.resolve(it.root, it.path)
            spread = (it.path and it.root != "removed" and body.to_root != "removed" and src.is_dir()
                      and not deps.roots.same_mount(it.root, body.to_root))
        except AppError:
            spread = False
        if not spread:
            units.append(("whole", it))
            continue
        name = PurePosixPath(it.path).name
        base = PurePosixPath(body.to_path) / name if body.to_path else PurePosixPath(name)
        top = deps.roots.path(it.root)
        for f in sorted(src.rglob("*")):
            if f.is_file() and not f.name.endswith(TMP_SUFFIX):
                units.append(("file", it.root, f.relative_to(top).as_posix(), (base / f.relative_to(src)).as_posix()))
        folders.append((it.root, src))
    return units


@router.post("/fs/move/batch")
async def move_batch(body: MoveBatchBody, deps: DepsDep):
    """Move files and folders, one row each; a folder going to another disk gets one row per file."""
    _check_dest(body.to_root)
    folders: list[tuple[str, Path]] = []
    units = await asyncio.to_thread(_units, deps, body, folders)

    async def handle(u: tuple) -> ItemResult:
        if u[0] == "whole":
            it = u[1]
            to_rel = await _move_item(deps, it.root, it.path, body.to_root, body.to_path)
            return ItemResult(None, it.path, f"Moved to {body.to_root}/{to_rel}")
        _, root, rel, to_rel = u
        src, dst = deps.roots.resolve(root, rel), deps.roots.resolve(body.to_root, to_rel)
        label_src, label_dst = f"{root}/{rel}", f"{body.to_root}/{to_rel}"
        try:
            await asyncio.to_thread(fileops.move, src, dst, same_mount=False)
        except AppError as exc:
            exc.detail = {**(exc.detail or {}), "path": rel}
            await record(deps.data, "fs_move", "failed", None, label_src, label_dst, exc.message)
            raise
        await _sync_records(deps, root, rel, body.to_root, to_rel)
        await record(deps.data, "fs_move", "ok", None, label_src, label_dst)
        return ItemResult(None, rel, f"Moved to {label_dst}")

    async def tidy(done: int, failed: int) -> None:
        for root, folder in folders:   # files that failed keep their folders; empty ones go
            for d in sorted((d for d in folder.rglob("*") if d.is_dir()), reverse=True):
                fileops.prune_empty_dirs(d, deps.roots.path(root))
            fileops.prune_empty_dirs(folder, deps.roots.path(root))
    return stream_batch(units, handle, ident=lambda _: None, on_summary=tidy)


def _remove_copied_tree(src: Path, dst: Path) -> None:
    """After a verified folder copy, remove source files that have an identical copy at dst."""
    for p in sorted(src.rglob("*"), reverse=True):
        if p.is_file():
            twin = dst / p.relative_to(src)
            if twin.is_file() and twin.stat().st_size == p.stat().st_size:
                p.unlink()
        elif p.is_dir():
            fileops.prune_empty_dirs(p, src.parent)
    fileops.prune_empty_dirs(src, src.parent)


@router.post("/fs/copy")
async def copy(body: CopyBody, deps: DepsDep):
    _check_dest(body.to_root)
    dest_dir = deps.roots.resolve(body.to_root, body.to_path)

    # removable media and copy targets are often FAT/exFAT, which can't hold : ? " * < > | in names
    clean = sanitize if body.to_root == "media" or body.to_root.startswith("target:") else None

    async def handle(item: Item) -> ItemResult:
        src = deps.roots.resolve(item.root, item.path)
        name = PurePosixPath(item.path).name or item.root
        if clean:
            name = clean(name)
        dst = dest_dir / name
        deps.roots.resolve(body.to_root, (PurePosixPath(body.to_path) / name).as_posix())  # stays inside
        label_src, label_dst = f"{item.root}/{item.path}", f"{body.to_root}/{body.to_path}/{name}".replace("//", "/")
        try:
            await asyncio.to_thread(fileops.copy, src, dst, clean)
        except AppError as exc:
            exc.detail = {**(exc.detail or {}), "path": item.path}
            await record(deps.data, "copy", "failed", None, label_src, label_dst, exc.message)
            raise
        await record(deps.data, "copy", "ok", None, label_src, label_dst)
        return ItemResult(None, item.path, f"Copied to {label_dst}")
    return stream_batch(body.items, handle, ident=lambda _: None)


def _write_upload(upload: UploadFile, dst: Path) -> None:
    tmp = tmp_path_for(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(tmp, "xb") as out:
            while chunk := upload.file.read(1024 * 1024):
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        if dst.exists():
            raise AppError("target_exists", f"{dst.name} already exists", 409, {"path": dst.name})
        tmp.rename(dst)
        fsync_dir(dst.parent)
    finally:
        if tmp.exists():
            tmp.unlink()


def _upload_name(filename: str | None) -> str:
    """A safe file name that keeps its extension even when the stem has to be shortened."""
    raw = PurePosixPath((filename or "upload").replace("\\", "/")).name
    stem, ext = PurePosixPath(raw).stem, PurePosixPath(raw).suffix
    if len(ext) > 10 or not ext.isascii() or not ext[1:].isalnum():  # not a real extension; checked later
        stem, ext = raw, ""
    return sanitize(stem, MAX_COMPONENT_BYTES - len(ext.encode())) + ext


@router.post("/upload")
async def upload(files: list[UploadFile], deps: DepsDep):
    folder = f"uploads/{date.today().isoformat()}"
    results = []
    for up in files:
        name = _upload_name(up.filename)
        rel = f"{folder}/{name}"
        try:
            if Path(name).suffix.lower() not in AUDIO_EXTS:
                raise AppError("unsupported_format", f"Not a supported audio file: {name}", 415, {"path": name})
            dst = deps.roots.resolve("incoming", rel)
            if dst.exists():
                raise AppError("target_exists", f"{name} already exists in {folder}", 409, {"path": rel})
            await asyncio.to_thread(_write_upload, up, dst)
            res = await scan_one(deps, "incoming", rel)
            await record(deps.data, "upload", "ok", res.file_id, None, f"incoming/{rel}")
            results.append({"ok": True, "path": rel, "file_id": res.file_id, "error": None})
        except AppError as exc:
            results.append({"ok": False, "path": rel, "file_id": None, "error": exc.body()})
        except OSError as exc:  # disk full, permissions: this file fails, the others still count
            err = AppError("upload_failed", f"Couldn't save {name}: {exc.strerror or exc}", 500, {"path": rel})
            results.append({"ok": False, "path": rel, "file_id": None, "error": err.body()})
    return {"results": results}
