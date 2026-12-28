import asyncio
from typing import Any

from fastapi import APIRouter
from musicman_common.errors import AppError
from pydantic import BaseModel

from ..deps import DepsDep
from ..editing import planned_library_path, save_tags
from ..layout import missing_required
from ..scanner import require_file
from ..streaming import ItemResult, stream_batch
from ..tags.cleanup import cleanup_suggestions
from ..tags.io import read_tags, taggable
from ..tags.model import TagFields

router = APIRouter()


class SaveTags(BaseModel):
    fields: TagFields
    cover_from: str | None = None
    accepted_suggestion_ids: list[int] = []


class PreviewPath(BaseModel):
    file_id: int
    fields: TagFields


class FileIds(BaseModel):
    file_ids: list[int]


ONLINE = ("musicbrainz", "acoustid")


def merged_suggestion(suggestions: list[dict]) -> tuple[dict, int | None]:
    """Per field, an online match beats offline cleanup. Returns (tag values, suggestion id with a cover)."""
    values: dict = {}
    cover_id = None
    for s in sorted(suggestions, key=lambda s: s["source"] in ONLINE):
        values.update({k: v for k, v in (s.get("fields") or {}).items()
                       if k in TagFields.model_fields and v not in (None, "")})
        if (s.get("fields") or {}).get("cover_url"):
            cover_id = s["id"]
    return values, cover_id


class BatchSet(BaseModel):
    file_ids: list[int]
    set: dict[str, Any]


@router.get("/files")
async def list_files(deps: DepsDep, root: str | None = None, status: str | None = None, q: str | None = None,
                     album_artist: str | None = None, album: str | None = None, offset: int = 0, limit: int = 100):
    return await deps.data.list_files(root=root, status=status, q=q, album_artist=album_artist, album=album,
                                      offset=offset, limit=limit)


@router.get("/files/{file_id}")
async def get_file(file_id: int, deps: DepsDep):
    return await deps.data.get_file(file_id)


@router.get("/files/{file_id}/edit")
async def edit_view(file_id: int, deps: DepsDep):
    rec = await deps.data.get_file(file_id)
    path = await require_file(deps, rec)
    current = await asyncio.to_thread(read_tags, path)
    fix = cleanup_suggestions(current)
    if fix:
        await deps.data.add_suggestion(file_id, "cleanup", fix)
    return {"file": rec, "current": current.model_dump(), "taggable": await asyncio.to_thread(taggable, path),
            "suggestions": await deps.data.list_suggestions(file_id)}


@router.post("/files/preview-path")
async def preview_path(body: PreviewPath, deps: DepsDep):
    rec = await deps.data.get_file(body.file_id)
    missing = missing_required(body.fields)
    new = None
    if rec["root"] == "music" and not missing:
        new = planned_library_path(rec, body.fields, "." + rec["rel_path"].rsplit(".", 1)[-1])
    return {"current_path": rec["rel_path"], "new_path": new, "missing": missing}


async def _cover_for(deps, cover_from: str | None) -> bytes | None:
    if not cover_from:
        return None
    from ..enrich.coverart import cover_from_suggestion
    return await cover_from_suggestion(deps, cover_from)


@router.put("/files/{file_id}/tags")
async def put_tags(file_id: int, body: SaveTags, deps: DepsDep):
    rec = await deps.data.get_file(file_id)
    cover = await _cover_for(deps, body.cover_from)
    out = await save_tags(deps, rec, body.fields, cover)
    for sid in body.accepted_suggestion_ids:
        await deps.data.patch_suggestion(sid, "accepted")
    return out


@router.post("/files/tags/batch")
async def batch_set(body: BatchSet, deps: DepsDep):
    unknown = set(body.set) - set(TagFields.model_fields)
    if unknown:
        raise AppError("invalid_request", "Unknown tag fields: " + ", ".join(sorted(unknown)), 422)

    async def handle(fid: int) -> ItemResult:
        rec = await deps.data.get_file(fid)
        path = await require_file(deps, rec)
        current = await asyncio.to_thread(read_tags, path)
        fields = TagFields(**(current.model_dump() | body.set))
        await save_tags(deps, rec, fields)
        return ItemResult(fid, rec["rel_path"], "Saved")
    return stream_batch(body.file_ids, handle)


@router.post("/files/tags/accept")
async def accept_batch(body: FileIds, deps: DepsDep):
    """Write every file's pending suggestions as they stand (the batch review's "accept all")."""
    async def handle(fid: int) -> ItemResult:
        rec = await deps.data.get_file(fid)
        path = await require_file(deps, rec)
        sugs = await deps.data.list_suggestions(fid)
        if not sugs:
            return ItemResult(fid, rec["rel_path"], "Nothing to accept")
        values, cover_id = merged_suggestion(sugs)
        current = await asyncio.to_thread(read_tags, path)
        has_cover = (rec.get("info") or {}).get("has_cover")
        cover = None
        if cover_id and not has_cover:
            try:
                cover = await _cover_for(deps, f"suggestion:{cover_id}")
            except AppError:
                cover = None  # no cover online: the tags are still worth saving
        await save_tags(deps, rec, TagFields(**(current.model_dump() | values)), cover)
        for s in sugs:
            await deps.data.patch_suggestion(s["id"], "accepted")
        return ItemResult(fid, rec["rel_path"], "Accepted")
    return stream_batch(body.file_ids, handle)
