"""/health (process up) and /ready (dependencies OK)."""
from collections.abc import Awaitable, Callable

from fastapi import APIRouter
from fastapi.responses import JSONResponse

ReadyCheck = Callable[[], Awaitable[dict[str, bool]]]


def health_router(ready_check: ReadyCheck) -> APIRouter:
    router = APIRouter()

    @router.get("/health")
    async def health():
        return {"status": "ok"}

    @router.get("/ready")
    async def ready():
        try:
            checks = await ready_check()
        except Exception:  # noqa: BLE001 - a failing check means not ready, never a 500
            checks = {"check": False}
        ok = all(checks.values())
        return JSONResponse({"status": "ready" if ok else "not_ready", "checks": checks},
                            status_code=200 if ok else 503)

    return router
