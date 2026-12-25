"""data service: owns the SQLite file; stores, never decides.

Run with: uvicorn --factory musicman_data.main:build_app
"""
from musicman_common.app import create_app

from .db import connect, migrate
from .routers import files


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
    app.include_router(files.router)
    return app

