"""data service: owns the SQLite file; stores, never decides.

Run with: uvicorn --factory musicman_data.main:build_app
"""
from musicman_common.app import create_app

from . import dbmetrics
from .db import connect, db_path, migrate
from .routers import activity, duplicates, files, suggestions


async def ready_check() -> dict[str, bool]:
    try:
        conn = connect()
        conn.execute("SELECT 1")
        conn.close()
        return {"db": True}
    except Exception:  # noqa: BLE001
        return {"db": False}


def build_app():
    conn = connect()
    migrate(conn)
    conn.close()
    app = create_app("data", ready_check)
    for r in (files.router, suggestions.router, duplicates.router, activity.router):
        app.include_router(r)
    dbmetrics.install(db_path, connect)
    return app

