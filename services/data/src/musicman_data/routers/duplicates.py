"""Duplicate groups. A file in an open group pulls new members into that same group."""
from typing import Literal

from fastapi import APIRouter
from musicman_common.errors import AppError
from pydantic import BaseModel

from ..db import session

router = APIRouter(prefix="/duplicate-groups")


class Member(BaseModel):
    file_id: int
    suggested_winner: bool = False
    reason: str = ""


class GroupIn(BaseModel):
    members: list[Member]


class GroupPatch(BaseModel):
    state: Literal["open", "resolved"]


def _load(conn, gid: int) -> dict:
    g = conn.execute("SELECT * FROM duplicate_groups WHERE id = ?", (gid,)).fetchone()
    if g is None:
        raise AppError("not_found", f"Duplicate group {gid} not found", 404)
    members = [{"file_id": m["file_id"], "suggested_winner": bool(m["suggested_winner"]), "reason": m["reason"]}
               for m in conn.execute("SELECT * FROM duplicate_members WHERE group_id = ? ORDER BY file_id",
                                     (gid,))]
    return {"id": g["id"], "state": g["state"], "created_at": g["created_at"], "members": members}


@router.post("")
def create(body: GroupIn) -> dict:
    ids = [m.file_id for m in body.members]
    with session() as conn:
        marks = ",".join("?" * len(ids))
        existing = conn.execute(
            f"SELECT DISTINCT g.id FROM duplicate_groups g JOIN duplicate_members m ON m.group_id = g.id "
            f"WHERE g.state = 'open' AND m.file_id IN ({marks}) ORDER BY g.id", ids).fetchall()
        if existing:
            gid = existing[0]["id"]
            for other in existing[1:]:  # fold any other open groups into the first
                conn.execute("INSERT OR IGNORE INTO duplicate_members SELECT ?, file_id, suggested_winner, reason "
                             "FROM duplicate_members WHERE group_id = ?", (gid, other["id"]))
                conn.execute("DELETE FROM duplicate_groups WHERE id = ?", (other["id"],))
        else:
            gid = conn.execute("INSERT INTO duplicate_groups DEFAULT VALUES").lastrowid
        if any(m.suggested_winner for m in body.members):
            conn.execute("UPDATE duplicate_members SET suggested_winner = 0 WHERE group_id = ?", (gid,))
        for m in body.members:
            conn.execute(
                "INSERT INTO duplicate_members (group_id, file_id, suggested_winner, reason) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (group_id, file_id) DO UPDATE SET "
                "suggested_winner = MAX(suggested_winner, excluded.suggested_winner), "
                "reason = CASE excluded.reason WHEN '' THEN reason ELSE excluded.reason END",
                (gid, m.file_id, int(m.suggested_winner), m.reason))
        return _load(conn, gid)


@router.get("")
def list_(state: str = "open") -> list[dict]:
    with session() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM duplicate_groups WHERE state = ? ORDER BY id",
                                             (state,))]
        return [_load(conn, i) for i in ids]


@router.get("/{gid}")
def get(gid: int) -> dict:
    with session() as conn:
        return _load(conn, gid)


@router.patch("/{gid}")
def patch(gid: int, body: GroupPatch) -> dict:
    with session() as conn:
        _load(conn, gid)
        conn.execute("UPDATE duplicate_groups SET state = ? WHERE id = ?", (body.state, gid))
        return _load(conn, gid)
