"""HTTP client for the business service. Forwards the request ID; business errors become AppErrors."""
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
from musicman_common.errors import AppError
from musicman_common.requestid import REQUEST_ID_HEADER, get_request_id


def _unreachable(exc: Exception) -> AppError:
    return AppError("service_unavailable", "The business service is unreachable", 503,
                    {"service": "business"})


def _error_from(r: httpx.Response, body: bytes | None = None) -> AppError:
    try:
        err = json.loads(body if body is not None else r.content)["error"]
    except Exception:  # noqa: BLE001 - not our error shape
        err = {"kind": "business_error", "message": f"Business service error (HTTP {r.status_code})"}
    return AppError(err.get("kind", "business_error"), err.get("message", "Business service error"),
                    r.status_code, err.get("detail"))


class BusinessClient:
    def __init__(self, base_url: str, transport: httpx.AsyncBaseTransport | None = None):
        self._http = httpx.AsyncClient(base_url=base_url, transport=transport,
                                       timeout=httpx.Timeout(30.0, read=300.0))

    async def aclose(self):
        await self._http.aclose()

    def _headers(self) -> dict:
        return {REQUEST_ID_HEADER: get_request_id()}

    async def request(self, method: str, path: str, **kw) -> Any:
        try:
            r = await self._http.request(method, path, headers=self._headers(), **kw)
        except httpx.HTTPError as exc:
            raise _unreachable(exc) from exc
        if r.status_code >= 400:
            raise _error_from(r)
        return r.json()

    async def get(self, url: str, /, **params) -> Any:
        return await self.request("GET", url, params={k: v for k, v in params.items() if v is not None})

    async def post(self, path: str, json_body: Any = None, **kw) -> Any:
        return await self.request("POST", path, json=json_body, **kw)

    async def put(self, path: str, json_body: Any = None) -> Any:
        return await self.request("PUT", path, json=json_body)

    async def stream(self, path: str, json_body: Any) -> AsyncIterator[dict]:
        """Yield the NDJSON lines of a business batch endpoint. No read timeout: batches can be long."""
        try:
            async with self._http.stream("POST", path, json=json_body, headers=self._headers(),
                                         timeout=httpx.Timeout(30.0, read=None)) as r:
                if r.status_code >= 400:
                    raise _error_from(r, await r.aread())
                async for line in r.aiter_lines():
                    if line.strip():
                        yield json.loads(line)
        except httpx.HTTPError as exc:
            raise _unreachable(exc) from exc

    async def ping(self) -> bool:
        try:
            return (await self._http.get("/health")).status_code == 200
        except httpx.HTTPError:
            return False
