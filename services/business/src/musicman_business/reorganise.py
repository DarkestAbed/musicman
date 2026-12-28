"""Reorganise library: put every library file at the path its tags call for."""
from pathlib import PurePosixPath

from musicman_common.errors import AppError

from .deps import Deps
from .layout import detect_compilations, library_rel_path
from .tags.model import TagFields


async def plan(deps: Deps, album_artist: str | None, album: str | None) -> dict:
    """Moves in an order that works, plus files that can't be placed and real collisions.

    A target held by a file that is itself moving away is not a collision. Moves run so that each target
    is free when its turn comes; in a cycle (A→B while B→A) one file is marked `park`: the runner first
    renames it out of the way.
    """
    files = await deps.data.all_files(root="music", status="library", album_artist=album_artist, album=album)
    compilations = detect_compilations(files)
    unplaceable: list[dict] = []
    wanted: dict[int, str] = {}
    by_id = {f["id"]: f for f in files}
    for f in sorted(files, key=lambda r: r["rel_path"]):
        tags = TagFields(**f["tags"])
        if f["id"] in compilations:
            tags.compilation = True
        try:
            rel = library_rel_path(tags, PurePosixPath(f["rel_path"]).suffix)
        except AppError as exc:
            unplaceable.append({"file_id": f["id"], "path": f["rel_path"], "missing": exc.detail["missing"]})
            continue
        if rel != f["rel_path"]:
            wanted[f["id"]] = rel

    # settle collisions: a target is free only if nothing stays there and no earlier mover claimed it
    collisions: list[dict] = []
    while True:
        leaving = {by_id[i]["rel_path"]: i for i in wanted}
        claimed: dict[str, int] = {}
        clash = None
        for fid in sorted(wanted, key=lambda i: by_id[i]["rel_path"]):
            rel = wanted[fid]
            stays = deps.roots.resolve("music", rel).exists() and rel not in leaving
            if stays or rel in claimed:
                clash = {"file_id": fid, "path": by_id[fid]["rel_path"], "to": rel,
                         "with_file_id": claimed.get(rel) or _holder(files, rel)}
                break
            claimed[rel] = fid
        if clash is None:
            break
        collisions.append(clash)
        del wanted[clash["file_id"]]   # it stays put, so its own path is no longer freed

    return {"moves": _ordered(by_id, wanted), "unplaceable": unplaceable, "collisions": collisions}


def _holder(files: list[dict], rel: str) -> int | None:
    return next((f["id"] for f in files if f["rel_path"] == rel), None)


def _ordered(by_id: dict[int, dict], wanted: dict[int, str]) -> list[dict]:
    remaining = [{"file_id": i, "from": by_id[i]["rel_path"], "to": wanted[i], "park": False}
                 for i in sorted(wanted, key=lambda i: by_id[i]["rel_path"])]
    order: list[dict] = []
    while remaining:
        occupied = {m["from"] for m in remaining if not m["park"]}
        ready = next((m for m in remaining if m["to"] not in occupied or m["to"] == m["from"]), None)
        if ready is None:  # a cycle: park the first file so the others can move
            next(m for m in remaining if not m["park"])["park"] = True
            continue
        remaining.remove(ready)
        order.append(ready)
    return order
