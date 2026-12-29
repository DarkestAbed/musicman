"""Saving tags: write to the file, then keep the library layout in step."""
import asyncio

from musicman_common.errors import AppError

from . import fileops
from .activity import record
from .deps import Deps
from .layout import VARIOUS, incoming_status, library_rel_path
from .scanner import file_snapshot, require_file
from .tags.io import write_tags
from .tags.model import TagFields


def planned_library_path(rec: dict, fields: TagFields, ext: str) -> str | None:
    """New rel path for a library file whose tags change its location, else None."""
    if rec["root"] != "music":
        return None
    if not fields.album_artist and not fields.compilation and rec["rel_path"].startswith(f"{VARIOUS}/"):
        fields = fields.model_copy(update={"compilation": True})  # filed as a compilation: it stays one
    rel = library_rel_path(fields, ext)
    return None if rel == rec["rel_path"] else rel


async def save_tags(deps: Deps, rec: dict, fields: TagFields, cover: bytes | None = None) -> dict:
    src = await require_file(deps, rec)
    new_rel = planned_library_path(rec, fields, src.suffix)
    dst = None
    if new_rel:
        dst = deps.roots.resolve("music", new_rel)
        if dst.exists():
            raise AppError("target_exists", f"Something already exists at {new_rel}", 409,
                           {"path": rec["rel_path"], "library_path": new_rel})
    label = f"{rec['root']}/{rec['rel_path']}"
    try:
        await asyncio.to_thread(write_tags, src, fields, cover)
    except AppError:
        raise
    except Exception as exc:
        await record(deps.data, "tag_write", "failed", rec["id"], label, None, str(exc))
        raise AppError("tag_write_failed", f"Couldn't write tags: {exc}", 500, {"path": rec["rel_path"]}) from exc
    await record(deps.data, "tag_write", "ok", rec["id"], label)
    path, rel = src, rec["rel_path"]
    if dst is not None:
        try:
            await asyncio.to_thread(fileops.move, src, dst, same_mount=True)
        except AppError as exc:
            await record(deps.data, "move", "failed", rec["id"], label, f"music/{new_rel}", exc.message)
            raise
        await record(deps.data, "move", "ok", rec["id"], label, f"music/{new_rel}")
        fileops.prune_empty_dirs(src.parent, deps.roots.path("music"))
        path, rel = dst, new_rel
    snap = await asyncio.to_thread(file_snapshot, path)
    if rec["root"] == "incoming" and rec.get("status") != "duplicate":   # a duplicate stays one until resolved
        snap["status"] = incoming_status(snap["tags"])
    return await deps.data.patch_file(rec["id"], rel_path=rel, **snap)
