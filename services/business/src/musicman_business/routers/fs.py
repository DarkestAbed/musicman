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


@router.post("/fs/move")
async def move(body: MoveBody, deps: DepsDep):
    _check_dest(body.to_root)
    if body.root == "removed":
        raise AppError("use_restore", "Use Restore to bring files back from removed", 400)
    src = deps.roots.resolve(body.root, body.path)
    if not body.path:
        raise AppError("invalid_request", "Can't move a whole top-level folder", 400)
    name = PurePosixPath(body.path).name
    to_rel = str(PurePosixPath(body.to_path) / name) if body.to_path else name
    dst = deps.roots.resolve(body.to_root, to_rel)
    same = deps.roots.same_mount(body.root, body.to_root)
    label_src, label_dst = f"{body.root}/{body.path}", f"{body.to_root}/{to_rel}"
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
        await record(deps.data, "fs_move", "failed", None, label_src, label_dst, exc.message)
        raise
    await _sync_records(deps, body.root, body.path, body.to_root, to_rel)
    await record(deps.data, "fs_move", "ok", None, label_src, label_dst)
    fileops.prune_empty_dirs(src.parent, deps.roots.path(body.root))
    return {"ok": True, "to_root": body.to_root, "to_path": to_rel}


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

    async def handle(item: Item) -> ItemResult:
        src = deps.roots.resolve(item.root, item.path)
        name = PurePosixPath(item.path).name or item.root
        dst = dest_dir / name
        deps.roots.resolve(body.to_root, (PurePosixPath(body.to_path) / name).as_posix())  # stays inside
        label_src, label_dst = f"{item.root}/{item.path}", f"{body.to_root}/{body.to_path}/{name}".replace("//", "/")
        try:
            await asyncio.to_thread(fileops.copy, src, dst)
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
