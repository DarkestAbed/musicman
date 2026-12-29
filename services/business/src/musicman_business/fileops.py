"""File operations that never lose a file.

- A move or copy never overwrites an existing file.
- Across mounts: copy to a temp name at the destination, fsync, verify size + hash, rename into place,
  and only then remove the source. Any failure removes the temp copy and leaves the source untouched.
- Sidecars (same stem: .lrc .cue .txt .nfo) travel with their track.
"""
import errno
import hashlib
import logging
import os
import shutil
from collections.abc import Callable
from pathlib import Path

from musicman_common.errors import AppError

from .durable import fsync_dir
from .paths import Roots
from .tags.io import TMP_SUFFIX, tmp_path_for

SIDECAR_EXTS = (".lrc", ".cue", ".txt", ".nfo")
log = logging.getLogger("musicman.fileops")
CHUNK = 1024 * 1024


def file_hash(path: Path) -> str:
    h = hashlib.blake2b(digest_size=20)
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def _tmp_for(dst: Path) -> Path:
    return tmp_path_for(dst)


def _check(src: Path, dst: Path) -> None:
    if not src.exists():
        raise AppError("file_missing", f"{src.name} no longer exists on disk", 404, {"path": str(src)})
    if dst.exists() or dst.is_symlink():
        raise AppError("target_exists", f"Something already exists at {dst.name}", 409, {"path": str(dst)})


def _copy_verified(src: Path, dst: Path) -> None:
    """Copy one file to dst via a verified temp file. Raises AppError('move_failed') on any failure."""
    tmp = _tmp_for(dst)
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with open(src, "rb") as fin, open(tmp, "xb") as fout:
            shutil.copyfileobj(fin, fout, CHUNK)
            fout.flush()
            os.fsync(fout.fileno())
        shutil.copystat(src, tmp)
        if tmp.stat().st_size != src.stat().st_size or file_hash(tmp) != file_hash(src):
            raise OSError(errno.EIO, "Copy verification failed (contents differ)")
        if dst.exists():
            raise AppError("target_exists", f"Something already exists at {dst.name}", 409, {"path": str(dst)})
        os.replace(tmp, dst)
        fsync_dir(dst.parent)
    except AppError:
        raise
    except OSError as exc:
        raise AppError("move_failed", f"Couldn't copy {src.name}: {exc.strerror or exc}", 500,
                       {"path": str(src)}) from exc
    finally:
        try:   # best effort: on a failing drive this can raise too, and must not hide the error above
            tmp.unlink(missing_ok=True)
        except OSError:
            log.warning("couldn't remove temp file %s", tmp)


def _sidecars(src: Path) -> list[Path]:
    return [src.with_suffix(ext) for ext in SIDECAR_EXTS if src.with_suffix(ext).is_file()]


def _move_one(src: Path, dst: Path, same_mount: bool) -> None:
    _check(src, dst)
    if same_mount:
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.rename(src, dst)
            return
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise AppError("move_failed", f"Couldn't move {src.name}: {exc.strerror or exc}", 500,
                               {"path": str(src)}) from exc
    _copy_verified(src, dst)
    try:
        src.unlink()
    except OSError as exc:
        raise AppError("move_failed", f"Copied {src.name} but couldn't remove the original: {exc.strerror}", 500,
                       {"path": str(src)}) from exc


def move(src: Path, dst: Path, *, same_mount: bool) -> Path:
    """Move a file (and its sidecars) to dst. Never overwrites."""
    sidecars = _sidecars(src) if src.is_file() else []
    _move_one(src, dst, same_mount)
    for sc in sidecars:  # the track has moved: a sidecar that can't follow stays put and is logged
        target = dst.with_suffix(sc.suffix)
        if not target.exists():
            try:
                _move_one(sc, target, same_mount)
            except AppError as exc:
                log.warning("sidecar left behind", extra={"path": str(sc), "error": exc.message})
    return dst


def copy(src: Path, dst: Path, clean: Callable[[str], str] | None = None) -> Path:
    """Copy a file or a whole folder to dst. Never removes the source, never overwrites.

    clean, if given, rewrites each name inside a copied folder (e.g. for drives that can't hold some characters).
    """
    if src.is_dir():
        _check(src, dst)
        for p in sorted(src.rglob("*")):
            if p.is_file() and not p.name.endswith(TMP_SUFFIX):
                parts = p.relative_to(src).parts
                target = dst.joinpath(*(map(clean, parts) if clean else parts))
                _check(p, target)
                _copy_verified(p, target)
        dst.mkdir(parents=True, exist_ok=True)
        return dst
    _check(src, dst)
    _copy_verified(src, dst)
    return dst


def prune_empty_dirs(start: Path, stop_at: Path) -> None:
    """Remove empty folders from start upwards, never touching stop_at itself."""
    stop = stop_at.resolve()
    cur = start
    while True:
        try:
            real = cur.resolve()
        except OSError:
            return
        if real == stop or not real.is_relative_to(stop):
            return
        try:
            cur.rmdir()  # only succeeds when empty
        except OSError:
            return
        cur = cur.parent


def free_name(base: Path) -> Path:
    """base if nothing is there, else the first free "name (n).ext" in the same folder."""
    if not base.exists():
        return base
    n = 1
    while True:
        cand = base.with_name(f"{base.stem} ({n}){base.suffix}")
        if not cand.exists():
            return cand
        n += 1


def removed_destination(roots: Roots, root: str, rel: str) -> Path:
    return free_name(roots.path("removed") / root / rel)
