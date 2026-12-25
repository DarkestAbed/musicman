"""Detect, review and resolve duplicates."""
import asyncio

from fastapi import APIRouter
from musicman_common.errors import AppError
from pydantic import BaseModel

from .. import fileops
from ..activity import record
from ..deps import Deps, DepsDep
from ..duplicates import find_duplicates, merge_fields
from ..editing import save_tags
from ..layout import library_rel_path
from ..quality import label, quality_key, winner_reason
from ..scanner import require_file
from ..streaming import ItemResult, stream_batch
from ..tags.io import read_cover, read_tags
from ..tags.model import AudioInfo, TagFields
from .library import move_to_library, remove_file

router = APIRouter()


class Resolve(BaseModel):
    winner_id: int
    apply_merge: bool = True


def _cand(r: dict) -> tuple[AudioInfo, TagFields, bool]:
    info = AudioInfo(**r["info"]) if r.get("info") else AudioInfo(format="", codec="", lossless=False)
    return info, TagFields(**(r.get("tags") or {})), info.has_cover


def rank(group: list[dict]) -> list[dict]:
    return sorted(group, key=lambda r: quality_key(*_cand(r)), reverse=True)


@router.post("/duplicates/detect")
async def detect(deps: DepsDep):
    incoming = await deps.data.all_files(root="incoming")
    library = await deps.data.all_files(root="music")
    groups = await asyncio.to_thread(find_duplicates, incoming, [*incoming, *library])

    async def handle(group: list[dict]) -> ItemResult:
        ranked = rank(group)
        best = ranked[0]
        members = [{"file_id": best["id"], "suggested_winner": True,
                    "reason": winner_reason(_cand(best), _cand(ranked[1]))}]
        members += [{"file_id": r["id"], "suggested_winner": False, "reason": ""} for r in ranked[1:]]
        g = await deps.data.add_group(members)
        for r in group:
            if r["root"] == "incoming":
                await deps.data.patch_file(r["id"], status="duplicate")
        names = ", ".join(r["rel_path"] for r in ranked)
        return ItemResult(None, best["rel_path"], f"Duplicate group {g['id']}: {names}")
    return stream_batch(groups, handle, ident=lambda _: None)


def _hash_or_none(path) -> str | None:
    try:
        return fileops.file_hash(path)
    except OSError:
        return None


async def _expand(deps: Deps, group: dict) -> dict:
    members = []
    for m in group["members"]:
        rec = await deps.data.get_file(m["file_id"])
        path = deps.roots.resolve(rec["root"], rec["rel_path"])
        h = await asyncio.to_thread(_hash_or_none, path) if path.is_file() else None
        info, tags, has_cover = _cand(rec)
        members.append({**m, "file": rec, "label": label(info) if rec.get("info") else "",
                        "missing": h is None, "hash": h, "duration": info.duration,
                        "completeness": quality_key(info, tags, has_cover)[-1]})
    hashes = [m.pop("hash") for m in members]
    for i, m in enumerate(members):
        m["exact_copy"] = hashes[i] is not None and hashes.count(hashes[i]) > 1
    return {**group, "members": members}


@router.get("/duplicates")
async def list_groups(deps: DepsDep):
    return [await _expand(deps, g) for g in await deps.data.list_groups("open")]


@router.post("/duplicates/{gid}/resolve")
async def resolve(gid: int, body: Resolve, deps: DepsDep):
    group = await deps.data.get_group(gid)
    ids = [m["file_id"] for m in group["members"]]
    if body.winner_id not in ids:
        raise AppError("not_a_member", "The chosen file isn't part of this duplicate group", 400)
    if group["state"] != "open":
        raise AppError("already_resolved", "This duplicate group is already resolved", 409)
    records = {i: await deps.data.get_file(i) for i in ids}
    winner = records[body.winner_id]
    win_path = await require_file(deps, winner)
    losers = []  # only losers still on disk need removing; removed or vanished ones are already out of the way
    for lo in rank([r for i, r in records.items() if i != body.winner_id]):
        if lo["root"] == "removed":
            continue
        if not deps.roots.resolve(lo["root"], lo["rel_path"]).is_file():
            await deps.data.patch_file(lo["id"], status="missing")
            continue
        losers.append(lo)

    if body.apply_merge:
        current = await asyncio.to_thread(read_tags, win_path)
        loser_tags, cover = [], None
        for lo in losers:
            p = deps.roots.resolve(lo["root"], lo["rel_path"])
            if p.is_file():
                loser_tags.append(await asyncio.to_thread(read_tags, p))
                if cover is None:
                    cover = await asyncio.to_thread(read_cover, p)
        extra = merge_fields(current, loser_tags)
        has_cover = await asyncio.to_thread(read_cover, win_path) is not None
        cover = None if has_cover else cover
        if extra or cover:
            winner = await save_tags(deps, winner, TagFields(**(current.model_dump() | extra)), cover)

    takes_library_slot = winner["root"] == "incoming" and any(lo["root"] == "music" for lo in losers)
    if takes_library_slot:  # refuse before anything is removed if the winner can't take the library slot
        try:
            library_rel_path(TagFields(**(winner.get("tags") or {})), win_path.suffix)
        except AppError as exc:
            exc.detail = {**(exc.detail or {}), "path": winner["rel_path"]}
            raise
    for lo in losers:
        await remove_file(deps, lo)
    if takes_library_slot:
        await move_to_library(deps, await deps.data.get_file(winner["id"]), compilation=False)
    elif winner["root"] == "incoming":
        await deps.data.patch_file(winner["id"], status="new")
    await deps.data.patch_group(gid, "resolved")
    await record(deps.data, "duplicate_resolved", "ok", winner["id"], None, None)
    return await deps.data.get_file(winner["id"])
