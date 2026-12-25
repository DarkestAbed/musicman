"""business service: the monolith. Only service that touches music files and external APIs.

Run with: uvicorn --factory musicman_business.main:build_app
"""
import os
from contextlib import asynccontextmanager

from musicman_common.app import create_app

from .config import Settings
from .dataclient import DataClient
from .deps import Deps
from .paths import Roots
from .routers import activity, duplicates, files, library, scan

ROUTERS = [scan.router, files.router, activity.router, library.router, duplicates.router]


def build_app(settings: Settings | None = None, data: DataClient | None = None):
    settings = settings or Settings()
    deps = Deps(settings, Roots(settings), data or DataClient(settings.data_url))

    async def ready_check() -> dict[str, bool]:
        checks = {"data": await deps.data.ping()}
        for name in ("incoming", "music", "removed"):
            p = deps.roots.path(name)
            checks[name] = p.is_dir() and os.access(p, os.W_OK)
        return checks

    @asynccontextmanager
    async def lifespan(_):
        yield
        await deps.data.aclose()

    app = create_app("business", ready_check, lifespan=lifespan)
    app.state.deps = deps
    for r in ROUTERS:
        app.include_router(r)
    return app
