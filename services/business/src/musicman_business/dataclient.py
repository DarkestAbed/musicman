"""HTTP client for the data service. Forwards the request ID; turns data errors into AppErrors."""
from typing import Any

import httpx
from musicman_common.errors import AppError
from musicman_common.requestid import REQUEST_ID_HEADER, get_request_id


class DataClient:
    def __init__(self, base_url: str, transport: httpx.AsyncBaseTransport | None = None):
        self._client = httpx.AsyncClient(base_url=base_url, timeout=30.0, transport=transport)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _req(self, method: str, path: str, **kw) -> Any:
        try:
            r = await self._client.request(method, path, headers={REQUEST_ID_HEADER: get_request_id()}, **kw)
        except httpx.HTTPError as exc:
            raise AppError("service_unavailable", "Data service is unreachable", 503, {"service": "data"}) from exc
        if r.status_code >= 400:
            try:
                err = r.json()["error"]
            except Exception:  # noqa: BLE001 - non-JSON error body
                err = {"kind": "data_error", "message": r.text[:200], "detail": None}
            detail = {"service": "data", **(err.get("detail") if isinstance(err.get("detail"), dict) else {})}
            raise AppError(err.get("kind", "data_error"), err.get("message", "Data service error"),
                           r.status_code, detail)
        return r.json()

    @staticmethod
    def _params(**kw) -> dict:
        return {k: v for k, v in kw.items() if v is not None}

    # files
    async def upsert_files(self, items: list[dict]) -> list[dict]:
        return await self._req("POST", "/files/upsert", json=items) if items else []

    async def list_files(self, *, root=None, status=None, q=None, album_artist=None, album=None,
                         offset=None, limit=None) -> dict:
        return await self._req("GET", "/files", params=self._params(
            root=root, status=status, q=q, album_artist=album_artist, album=album, offset=offset, limit=limit))

    async def albums(self, *, root=None, status=None, album_artist=None) -> list[dict]:
        return await self._req("GET", "/files/albums", params=self._params(root=root, status=status,
                                                                         album_artist=album_artist))

    async def all_files(self, **filters) -> list[dict]:
        out, offset = [], 0
        while True:
            page = await self.list_files(**filters, offset=offset, limit=5000)
            out.extend(page["items"])
            offset += len(page["items"])
            if not page["items"] or offset >= page["total"]:
                return out

    async def get_file(self, file_id: int) -> dict:
        return await self._req("GET", f"/files/{file_id}")

    async def patch_file(self, file_id: int, **changes) -> dict:
        return await self._req("PATCH", f"/files/{file_id}", json=changes)

    async def reconcile(self, root: str, present: list[str]) -> dict:
        return await self._req("POST", "/files/reconcile", json={"root": root, "present": present})

    async def index(self, root: str) -> dict[str, list]:
        return await self._req("GET", "/files/index", params={"root": root})

    # suggestions
    async def add_suggestion(self, file_id: int, source: str, fields: dict, candidates: list | None = None) -> dict:
        return await self._req("POST", "/suggestions", json={"file_id": file_id, "source": source,
                                                             "fields": fields, "candidates": candidates})

    async def list_suggestions(self, file_id: int | None = None, state: str = "pending") -> list[dict]:
        return await self._req("GET", "/suggestions", params=self._params(file_id=file_id, state=state))

    async def get_suggestion(self, sid: int) -> dict:
        return await self._req("GET", f"/suggestions/{sid}")

    async def patch_suggestion(self, sid: int, state: str) -> dict:
        return await self._req("PATCH", f"/suggestions/{sid}", json={"state": state})

    # duplicates
    async def add_group(self, members: list[dict]) -> dict:
        return await self._req("POST", "/duplicate-groups", json={"members": members})

    async def list_groups(self, state: str = "open") -> list[dict]:
        return await self._req("GET", "/duplicate-groups", params={"state": state})

    async def get_group(self, gid: int) -> dict:
        return await self._req("GET", f"/duplicate-groups/{gid}")

    async def patch_group(self, gid: int, state: str) -> dict:
        return await self._req("PATCH", f"/duplicate-groups/{gid}", json={"state": state})

    # activity
    async def log_activity(self, entry: dict) -> dict:
        return await self._req("POST", "/activity", json=entry)

    async def list_activity(self, **params) -> dict:
        return await self._req("GET", "/activity", params=self._params(**params))

    async def ping(self) -> bool:
        try:
            r = await self._client.get("/ready")
            return r.status_code == 200
        except httpx.HTTPError:
            return False
