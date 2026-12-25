"""Reorganise library: put every library file at the path its tags call for."""
from pathlib import PurePosixPath

from musicman_common.errors import AppError

from .deps import Deps
from .layout import detect_compilations, library_rel_path
from .tags.model import TagFields


async def plan(deps: Deps, album_artist: str | None, album: str | None) -> dict:
    files = await deps.data.all_files(root="music", status="library", album_artist=album_artist, album=album)
    compilations = detect_compilations(files)
    moves, unplaceable, collisions = [], [], []
    claimed: dict[str, int] = {f["rel_path"]: f["id"] for f in files}
    targets: dict[str, dict] = {}
    for f in sorted(files, key=lambda r: r["rel_path"]):
        tags = TagFields(**f["tags"])
        if f["id"] in compilations:
            tags.compilation = True
        try:
            rel = library_rel_path(tags, PurePosixPath(f["rel_path"]).suffix)
        except AppError as exc:
            unplaceable.append({"file_id": f["id"], "path": f["rel_path"], "missing": exc.detail["missing"]})
            continue
        if rel == f["rel_path"]:
            continue
        occupied = deps.roots.resolve("music", rel).exists() or rel in targets
        if occupied:
            other = targets.get(rel, {}).get("file_id") or claimed.get(rel)
            collisions.append({"file_id": f["id"], "path": f["rel_path"], "to": rel, "with_file_id": other})
            continue
        targets[rel] = {"file_id": f["id"], "from": f["rel_path"], "to": rel}
        moves.append(targets[rel])
    return {"moves": moves, "unplaceable": unplaceable, "collisions": collisions}
