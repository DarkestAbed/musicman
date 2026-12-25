from fastapi import APIRouter

from ..deps import DepsDep

router = APIRouter()


@router.get("/files")
async def list_files(deps: DepsDep, root: str | None = None, status: str | None = None, q: str | None = None,
                     album_artist: str | None = None, album: str | None = None, offset: int = 0, limit: int = 100):
    return await deps.data.list_files(root=root, status=status, q=q, album_artist=album_artist, album=album,
                                      offset=offset, limit=limit)


@router.get("/files/{file_id}")
async def get_file(file_id: int, deps: DepsDep):
    return await deps.data.get_file(file_id)
