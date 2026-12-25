"""Tag suggestions waiting for the owner's review. One pending suggestion per file and source."""
import json
from typing import Any, Literal

from fastapi import APIRouter
from musicman_common.errors import AppError
from pydantic import BaseModel

from ..db import session

router = APIRouter(prefix="/suggestions")

Source = Literal["cleanup", "musicbrainz", "acoustid", "duplicate_merge"]


class SuggestionIn(BaseModel):
    file_id: int
    source: Source
    fields: dict[str, Any] = {}
    candidates: list[Any] | None = None


class SuggestionPatch(BaseModel):
    state: Literal["accepted", "discarded", "pending"]


def _row(r) -> dict:
    return {"id": r["id"], "file_id": r["file_id"], "source": r["source"], "fields": json.loads(r["fields"]),
            "candidates": json.loads(r["candidates"]) if r["candidates"] else None,
            "state": r["state"], "created_at": r["created_at"]}


@router.post("")
def create(body: SuggestionIn) -> dict:
    with session() as conn:
        if conn.execute("SELECT 1 FROM files WHERE id = ?", (body.file_id,)).fetchone() is None:
            raise AppError("not_found", f"File {body.file_id} not found", 404)
        conn.execute("UPDATE suggestions SET state = 'discarded' "
                     "WHERE file_id = ? AND source = ? AND state = 'pending'", (body.file_id, body.source))
        cur = conn.execute(
            "INSERT INTO suggestions (file_id, source, fields, candidates) VALUES (?, ?, ?, ?)",
            (body.file_id, body.source, json.dumps(body.fields),
             json.dumps(body.candidates) if body.candidates is not None else None))
        return _row(conn.execute("SELECT * FROM suggestions WHERE id = ?", (cur.lastrowid,)).fetchone())


@router.get("")
def list_(file_id: int | None = None, state: str = "pending") -> list[dict]:
    q, args = "SELECT * FROM suggestions WHERE state = ?", [state]
    if file_id is not None:
        q += " AND file_id = ?"
        args.append(file_id)
    with session() as conn:
        return [_row(r) for r in conn.execute(q + " ORDER BY id", args)]


@router.get("/{sid}")
def get(sid: int) -> dict:
    with session() as conn:
        r = conn.execute("SELECT * FROM suggestions WHERE id = ?", (sid,)).fetchone()
    if r is None:
        raise AppError("not_found", f"Suggestion {sid} not found", 404)
    return _row(r)


@router.patch("/{sid}")
def patch(sid: int, body: SuggestionPatch) -> dict:
    with session() as conn:
        conn.execute("UPDATE suggestions SET state = ? WHERE id = ?", (body.state, sid))
    return get(sid)
