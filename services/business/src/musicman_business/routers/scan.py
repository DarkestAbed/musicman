from fastapi import APIRouter
from musicman_common.errors import AppError

from ..deps import DepsDep
from ..scanner import SCANNABLE, plan_scan, scan_one
from ..streaming import stream_batch

router = APIRouter()


@router.post("/scan/{root}")
async def scan(root: str, deps: DepsDep):
    if root not in SCANNABLE:
        raise AppError("invalid_root", "Only incoming and music can be scanned", 400)
    todo = await plan_scan(deps, root)
    return stream_batch(todo, lambda rel: scan_one(deps, root, rel), ident=lambda _: None)
