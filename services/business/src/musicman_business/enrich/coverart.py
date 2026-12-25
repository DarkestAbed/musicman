"""Cover Art Archive: download a front cover when the owner saves."""
from musicman_common.errors import AppError

from .http import call


async def fetch_cover(http, url: str) -> bytes | None:
    r = await call(http, "coverart", None, "GET", url, follow_redirects=True)
    return r.content if r.status_code == 200 and r.content else None


async def cover_from_suggestion(deps, ref: str) -> bytes:
    if not ref.startswith("suggestion:") or not ref.removeprefix("suggestion:").isdigit():
        raise AppError("invalid_request", "cover_from must look like suggestion:<id>", 422)
    sug = await deps.data.get_suggestion(int(ref.removeprefix("suggestion:")))
    url = (sug.get("fields") or {}).get("cover_url")
    if not url:
        raise AppError("cover_unavailable", "That suggestion has no cover", 404)
    data = await fetch_cover(deps.enricher.http, url)
    if data is None:
        raise AppError("cover_unavailable", "No cover is available for that release", 404)
    return data
