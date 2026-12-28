"""Files: one row per audio file musicman knows about, keyed by (root, rel_path)."""
import json
import sqlite3
from typing import Any

from fastapi import APIRouter
from musicman_common.errors import AppError
from pydantic import BaseModel

from ..db import fold, session

router = APIRouter(prefix="/files")

INDEXED_TAGS = ("title", "artist", "album", "album_artist", "mb_recording_id")


class FileUpsert(BaseModel):
    root: str
    rel_path: str
    size: int = 0
    mtime: float = 0
    info: dict[str, Any] = {}
    tags: dict[str, Any] = {}
    status: str | None = None
    fingerprint: str | None = None
    acoustid_id: str | None = None


class FilePatch(BaseModel):
    root: str | None = None
    rel_path: str | None = None
    size: int | None = None
    mtime: float | None = None
    status: str | None = None
    info: dict[str, Any] | None = None
    tags: dict[str, Any] | None = None
    fingerprint: str | None = None
    acoustid_id: str | None = None
    content_hash: str | None = None
    original_root: str | None = None
    original_rel_path: str | None = None


class Reconcile(BaseModel):
    root: str
    present: list[str]


def row_to_record(row) -> dict:
    return {
        "id": row["id"], "root": row["root"], "rel_path": row["rel_path"], "size": row["size"],
        "mtime": row["mtime"], "status": row["status"], "info": json.loads(row["info"]),
        "tags": json.loads(row["tags"]), "fingerprint": row["fingerprint"],
        "acoustid_id": row["acoustid_id"], "content_hash": row["content_hash"],
        "original_root": row["original_root"], "original_rel_path": row["original_rel_path"],
        "updated_at": row["updated_at"],
    }


def _derived(info: dict, tags: dict, rel_path: str) -> dict:
    d = {k: tags.get(k) for k in INDEXED_TAGS}
    d["duration"] = info.get("duration")
    d["search"] = fold(" ".join(v for v in (tags.get("title"), tags.get("artist"), tags.get("album"),
                                             tags.get("album_artist"), rel_path) if v))
    return d


def get_record(conn, file_id: int) -> dict:
    row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    if row is None:
        raise AppError("not_found", f"File {file_id} not found", 404)
    return row_to_record(row)


@router.post("/upsert")
def upsert(items: list[FileUpsert]) -> list[dict]:
    out = []
    with session() as conn:
        for it in items:
            d = _derived(it.info, it.tags, it.rel_path)
            conn.execute(
                """INSERT INTO files (root, rel_path, size, mtime, status, info, tags, title, artist, album,
                       album_artist, mb_recording_id, duration, fingerprint, acoustid_id, search)
                   VALUES (:root, :rel_path, :size, :mtime, COALESCE(:status, 'new'), :info, :tags, :title,
                       :artist, :album, :album_artist, :mb_recording_id, :duration, :fingerprint, :acoustid_id,
                       :search)
                   ON CONFLICT (root, rel_path) DO UPDATE SET
                       size = excluded.size, mtime = excluded.mtime,
                       status = COALESCE(:status, CASE files.status WHEN 'missing' THEN excluded.status
                                                  ELSE files.status END),
                       info = excluded.info, tags = excluded.tags, title = excluded.title,
                       artist = excluded.artist, album = excluded.album, album_artist = excluded.album_artist,
                       mb_recording_id = excluded.mb_recording_id, duration = excluded.duration,
                       search = excluded.search,
                       fingerprint = COALESCE(excluded.fingerprint, files.fingerprint),
                       acoustid_id = COALESCE(excluded.acoustid_id, files.acoustid_id),
                       content_hash = NULL,
                       updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')""",
                {"root": it.root, "rel_path": it.rel_path, "size": it.size, "mtime": it.mtime,
                 "status": it.status, "info": json.dumps(it.info), "tags": json.dumps(it.tags),
                 "fingerprint": it.fingerprint, "acoustid_id": it.acoustid_id, **d},
            )
            row = conn.execute("SELECT * FROM files WHERE root = ? AND rel_path = ?",
                               (it.root, it.rel_path)).fetchone()
            out.append(row_to_record(row))
    return out


@router.get("")
def list_files(root: str | None = None, status: str | None = None, q: str | None = None,
               album_artist: str | None = None, album: str | None = None,
               offset: int = 0, limit: int = 100) -> dict:
    where, args = [], []
    if root:
        where.append("root = ?")
        args.append(root)
    if status:
        marks = ",".join("?" * len(status.split(",")))
        where.append(f"status IN ({marks})")
        args.extend(status.split(","))
    if album_artist is not None:
        where.append("COALESCE(NULLIF(album_artist, ''), artist) = ?")
        args.append(album_artist)
    if album is not None:
        where.append("album = ?")
        args.append(album)
    if q:
        where.append("search LIKE ?")
        args.append(f"%{fold(q)}%")
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    limit = max(1, min(limit, 10000))
    with session() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM files {clause}", args).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM files {clause} ORDER BY album_artist, album, rel_path LIMIT ? OFFSET ?",
            [*args, limit, offset]).fetchall()
    return {"items": [row_to_record(r) for r in rows], "total": total}


@router.get("/albums")
def albums(root: str | None = None, status: str | None = None, album_artist: str | None = None) -> list[dict]:
    """Album artist → album → track count, for browsing the library."""
    key = "COALESCE(NULLIF(album_artist, ''), artist)"
    where, args = [f"{key} IS NOT NULL", "album IS NOT NULL"], []
    if root:
        where.append("root = ?")
        args.append(root)
    if status:
        where.append(f"status IN ({','.join('?' * len(status.split(',')))})")
        args.extend(status.split(","))
    if album_artist is not None:
        where.append(f"{key} = ?")
        args.append(album_artist)
    with session() as conn:
        rows = conn.execute(f"SELECT {key} AS aa, album, COUNT(*) AS n FROM files WHERE {' AND '.join(where)} "
                            f"GROUP BY aa, album ORDER BY aa COLLATE NOCASE, album COLLATE NOCASE", args).fetchall()
    return [{"album_artist": r["aa"], "album": r["album"], "tracks": r["n"]} for r in rows]


@router.get("/index")
def index(root: str) -> dict[str, list]:
    with session() as conn:
        rows = conn.execute("SELECT rel_path, size, mtime FROM files WHERE root = ? AND status != 'missing'",
                            (root,)).fetchall()
    return {r["rel_path"]: [r["size"], r["mtime"]] for r in rows}


@router.post("/reconcile")
def reconcile(body: Reconcile) -> dict:
    present = set(body.present)
    with session() as conn:
        rows = conn.execute("SELECT id, rel_path FROM files WHERE root = ? AND status != 'missing'",
                            (body.root,)).fetchall()
        gone = [r["id"] for r in rows if r["rel_path"] not in present]
        conn.executemany("UPDATE files SET status = 'missing' WHERE id = ?", [(i,) for i in gone])
    return {"missing": len(gone)}


@router.get("/{file_id}")
def get_file(file_id: int) -> dict:
    with session() as conn:
        return get_record(conn, file_id)


@router.patch("/{file_id}")
def patch_file(file_id: int, body: FilePatch) -> dict:
    changes = body.model_dump(exclude_unset=True)
    with session() as conn:
        current = get_record(conn, file_id)
        if not changes:
            return current
        cols = {}
        for k, v in changes.items():
            cols[k] = json.dumps(v) if k in ("info", "tags") else v
        info = changes.get("info", current["info"])
        tags = changes.get("tags", current["tags"])
        cols.update(_derived(info, tags, changes.get("rel_path", current["rel_path"])))
        sets = ", ".join(f"{k} = :{k}" for k in cols)
        if "root" in changes or "rel_path" in changes:
            # a record for a file that vanished from this path gives way to the file now moving there
            conn.execute("DELETE FROM files WHERE root = ? AND rel_path = ? AND status = 'missing' AND id != ?",
                         (changes.get("root", current["root"]), changes.get("rel_path", current["rel_path"]),
                          file_id))
        try:
            conn.execute(f"UPDATE files SET {sets}, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') "
                         "WHERE id = :id", {**cols, "id": file_id})
        except sqlite3.IntegrityError as exc:  # unique (root, rel_path) clash
            raise AppError("conflict", "Another file record already has that path", 409) from exc
        return get_record(conn, file_id)
