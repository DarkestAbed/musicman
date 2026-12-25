"""Activity history: every file action musicman takes."""
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from ..db import session

router = APIRouter(prefix="/activity")


class ActivityIn(BaseModel):
    action: str
    file_id: int | None = None
    src: str | None = None
    dst: str | None = None
    outcome: Literal["ok", "failed"]
    error: str | None = None
    request_id: str | None = None


@router.post("")
def create(body: ActivityIn) -> dict:
    with session() as conn:
        cur = conn.execute(
            "INSERT INTO activity (action, file_id, src, dst, outcome, error, request_id) "
            "VALUES (:action, :file_id, :src, :dst, :outcome, :error, :request_id)", body.model_dump())
        return dict(conn.execute("SELECT * FROM activity WHERE id = ?", (cur.lastrowid,)).fetchone())


@router.get("")
def list_(action: str | None = None, outcome: str | None = None, file_id: int | None = None,
          offset: int = 0, limit: int = 100) -> dict:
    where, args = [], []
    for col, val in (("action", action), ("outcome", outcome), ("file_id", file_id)):
        if val is not None:
            where.append(f"{col} = ?")
            args.append(val)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    with session() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM activity {clause}", args).fetchone()[0]
        rows = conn.execute(f"SELECT * FROM activity {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
                            [*args, max(1, min(limit, 1000)), offset]).fetchall()
    return {"items": [dict(r) for r in rows], "total": total}
