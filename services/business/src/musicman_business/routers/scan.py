from fastapi import APIRouter
from musicman_common.errors import AppError

from ..activity import record
from ..deps import DepsDep
from ..scanner import SCANNABLE, bad_name, plan_scan, scan_one
from ..streaming import stream_batch

router = APIRouter()


@router.post("/scan/{root}")
async def scan(root: str, deps: DepsDep, manual: bool = False):
    if root not in SCANNABLE:
        raise AppError("invalid_root", "Only incoming and music can be scanned", 400)
    bad: list[str] = []
    todo = await plan_scan(deps, root, bad)
    items = [(True, rel) for rel in todo] + [(False, rel) for rel in bad]
    async def summary(done: int, failed: int) -> None:
        # opening Incoming scans every time: those are history only if they found something; a rescan the
        # owner asked for always is
        if done or failed or manual:
            await record(deps.data, "scan", "failed" if failed else "ok", None,
                         f"{root} ({done} read, {failed} failed)")
    return stream_batch(items, lambda it: scan_one(deps, root, it[1]) if it[0] else bad_name(it[1]),
                        ident=lambda _: None, on_summary=summary)
