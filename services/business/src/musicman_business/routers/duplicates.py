from fastapi import APIRouter

from ..deps import DepsDep

router = APIRouter()


@router.get("/duplicates")
async def list_groups(deps: DepsDep):
    return await deps.data.list_groups("open")
