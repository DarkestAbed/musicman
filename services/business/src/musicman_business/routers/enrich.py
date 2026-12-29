"""POST /enrich: suggestions for a batch. Nothing is written to files here."""
import asyncio

from fastapi import APIRouter
from musicman_common.errors import AppError
from pydantic import BaseModel

from ..deps import Deps, DepsDep
from ..enrich.matching import group_by_album
from ..enrich.musicbrainz import fields_from_track
from ..scanner import require_file
from ..streaming import ItemResult, stream_batch

router = APIRouter()
LARGE_BATCH = 50


class EnrichBody(BaseModel):
    file_ids: list[int]


class Pick(BaseModel):
    suggestion_id: int
    index: int


class ApplyRelease(BaseModel):
    file_ids: list[int]
    release_id: str


async def _load(deps: Deps, ids: list[int]) -> dict[int, dict]:
    out = {}
    for fid in ids:
        try:
            out[fid] = await deps.data.get_file(fid)
        except AppError:
            pass
    return out


async def _needs_review(deps: Deps, rec: dict) -> None:
    """Suggestions found online wait for the owner: the incoming file goes back to needs review."""
    if rec["root"] == "incoming" and rec.get("status") != "duplicate":   # a duplicate stays one until resolved
        await deps.data.patch_file(rec["id"], status="needs_review")


async def _store_album(deps: Deps, rec: dict, release, track, candidates, file_ids: list[int]) -> ItemResult:
    if track is None:
        raise AppError("unmatched_track", "Couldn't match this file to a track on the album; pick it by hand", 422,
                       {"path": rec["rel_path"]})
    cands = [{**c, "selected": c["id"] == release.id, "file_ids": file_ids} for c in candidates] or \
        [{"id": release.id, "title": release.title, "artist": release.artist, "date": release.date,
          "selected": True, "file_ids": file_ids}]
    await deps.data.add_suggestion(rec["id"], "musicbrainz", fields_from_track(release, track), cands)
    await _needs_review(deps, rec)
    return ItemResult(rec["id"], rec["rel_path"], f"Matched to {release.title} – track {track.position}")


@router.post("/enrich")
async def enrich(body: EnrichBody, deps: DepsDep):
    records = await _load(deps, body.file_ids)
    album_of: dict[int, int] = {}
    groups = [g for g in group_by_album(list(records.values()))
              if len(g) > 1 and (g[0].get("tags") or {}).get("album")]
    for i, g in enumerate(groups):
        for r in g:
            album_of[r["id"]] = i
    pending: dict[int, asyncio.Task] = {}
    enr = deps.enricher

    async def handle(fid: int) -> ItemResult:
        rec = records.get(fid) or await deps.data.get_file(fid)
        path = await require_file(deps, rec)
        if fid in album_of:
            gi = album_of[fid]
            if gi not in pending:
                pending[gi] = asyncio.ensure_future(enr.album_match(groups[gi]))
            release, candidates, mapping = await pending[gi]
            return await _store_album(deps, rec, release, mapping.get(fid), candidates,
                                      [r["id"] for r in groups[gi]])
        source, cands, acoustid_id = await enr.single_match(rec, path)
        if acoustid_id:
            await deps.data.patch_file(fid, acoustid_id=acoustid_id)
        await deps.data.add_suggestion(fid, source, cands[0]["fields"], cands)
        await _needs_review(deps, rec)
        f = cands[0]["fields"]
        return ItemResult(fid, rec["rel_path"], f"Found {f.get('artist', '?')} – {f.get('title', '?')}")

    headers = {"X-Musicman-Warning": "large-batch"} if len(body.file_ids) > LARGE_BATCH else None
    order = sorted(body.file_ids, key=lambda i: album_of.get(i, len(groups)))
    return stream_batch(order, handle, headers=headers)


@router.post("/enrich/apply-release")
async def apply_release(body: ApplyRelease, deps: DepsDep):
    records = list((await _load(deps, body.file_ids)).values())
    if not records:
        raise AppError("not_found", "None of those files exist", 404)
    release, _, mapping = await deps.enricher.album_match(records, release_id=body.release_id)
    mapped, unmatched = 0, []
    for rec in records:
        track = mapping.get(rec["id"])
        if track is None:
            unmatched.append(rec["id"])
            continue
        old = [s for s in await deps.data.list_suggestions(rec["id"]) if s["source"] == "musicbrainz"]
        cands = old[0]["candidates"] if old and old[0]["candidates"] else []
        cands = [{**c, "selected": c.get("id") == release.id,
                  "file_ids": c.get("file_ids") or [r["id"] for r in records]} for c in cands]
        await deps.data.add_suggestion(rec["id"], "musicbrainz", fields_from_track(release, track), cands)
        mapped += 1
    return {"release_id": release.id, "mapped": mapped, "unmatched": unmatched}


@router.post("/enrich/pick")
async def pick(body: Pick, deps: DepsDep):
    """Switch a single-file suggestion to another of its track candidates."""
    sug = await deps.data.get_suggestion(body.suggestion_id)
    cands = sug.get("candidates") or []
    if not 0 <= body.index < len(cands) or "fields" not in cands[body.index]:
        raise AppError("invalid_request", "No such candidate for this suggestion", 422)
    await deps.data.add_suggestion(sug["file_id"], sug["source"], cands[body.index]["fields"],
                                   [{**c, "selected": i == body.index} for i, c in enumerate(cands)])
    return {"ok": True}
