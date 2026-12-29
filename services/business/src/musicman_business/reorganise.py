"""Reorganise library: put every library file at the path its tags call for."""
import asyncio
import heapq
from collections.abc import Callable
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

    exists = deps.roots.resolve
    wanted, collisions = await asyncio.to_thread(
        lambda: settle(by_id, wanted, lambda rel: exists("music", rel).exists()))
    moves = await asyncio.to_thread(_ordered, by_id, wanted)
    return {"moves": moves, "unplaceable": unplaceable, "collisions": collisions}


def settle(by_id: dict[int, dict], wanted: dict[int, str],
           exists: Callable[[str], bool]) -> tuple[dict[int, str], list[dict]]:
    """Drop the moves whose target is taken; (moves that can go ahead, collisions).

    A target is free only if nothing stays there and no earlier mover (by current path) claimed it. A mover
    that has to stay keeps its own path, so whoever claimed that path now clashes with it too (a cascade).
    Each target is looked up on disk once.
    """
    wanted = dict(wanted)
    holder = {f["rel_path"]: i for i, f in by_id.items()}
    leaving = {by_id[i]["rel_path"] for i in wanted}
    on_disk: dict[str, bool] = {}
    claimed: dict[str, int] = {}
    collisions: list[dict] = []

    def stay(fid: int, rel: str, with_id: int | None) -> None:
        while True:
            collisions.append({"file_id": fid, "path": by_id[fid]["rel_path"], "to": rel, "with_file_id": with_id})
            del wanted[fid]
            own = by_id[fid]["rel_path"]
            leaving.discard(own)
            nxt = claimed.pop(own, None)   # whoever was moving into this file's path now clashes with it
            if nxt is None:
                return
            fid, rel, with_id = nxt, own, holder.get(own)

    for fid in sorted(wanted, key=lambda i: by_id[i]["rel_path"]):
        if fid not in wanted:
            continue
        rel = wanted[fid]
        if rel not in on_disk:
            on_disk[rel] = exists(rel)
        if (on_disk[rel] and rel not in leaving) or rel in claimed:
            stay(fid, rel, claimed.get(rel) or holder.get(rel))
        else:
            claimed[rel] = fid
    return wanted, collisions


def _ordered(by_id: dict[int, dict], wanted: dict[int, str]) -> list[dict]:
    """Moves so each target is free when its turn comes; the first ready move by current path goes next."""
    moves = [{"file_id": i, "from": by_id[i]["rel_path"], "to": wanted[i], "park": False}
             for i in sorted(wanted, key=lambda i: by_id[i]["rel_path"])]
    occupied = {m["from"]: n for n, m in enumerate(moves)}        # paths still held by a file yet to move
    ready = [n for n, m in enumerate(moves) if m["to"] not in occupied]
    heapq.heapify(ready)
    done = [False] * len(moves)
    order: list[dict] = []
    next_park = 0

    def free(path: str) -> None:
        n = occupied.pop(path, None)
        if n is not None:
            waiting = into.get(path)
            if waiting is not None and not done[waiting]:
                heapq.heappush(ready, waiting)

    into = {m["to"]: n for n, m in enumerate(moves)}
    while len(order) < len(moves):
        if not ready:   # a cycle: park the first file still waiting so the others can move
            while done[next_park] or moves[next_park]["park"]:
                next_park += 1
            moves[next_park]["park"] = True
            free(moves[next_park]["from"])
            continue
        n = heapq.heappop(ready)
        if done[n]:
            continue
        done[n] = True
        order.append(moves[n])
        free(moves[n]["from"])
    return order
