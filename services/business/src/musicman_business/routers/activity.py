from fastapi import APIRouter

from ..deps import DepsDep

router = APIRouter()


@router.get("/activity")
async def list_activity(deps: DepsDep, action: str | None = None, outcome: str | None = None, file_id: int | None = None,
                        offset: int = 0, limit: int = 100):
    return await deps.data.list_activity(action=action, outcome=outcome, file_id=file_id, offset=offset,
                                         limit=limit)
