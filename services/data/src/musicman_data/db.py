"""SQLite access. One short-lived connection per request; WAL so reads don't block writes."""
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = Path(__file__).parent / "migrations"


def db_path() -> str:
    return os.environ.get("DB_PATH", "/data/musicman.db")


def connect(path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or db_path(), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version TEXT PRIMARY KEY)")
    done = {r[0] for r in conn.execute("SELECT version FROM schema_version")}
    for sql in sorted(MIGRATIONS.glob("*.sql")):
        if sql.stem in done:
            continue
        with conn:
            conn.executescript(sql.read_text())
            conn.execute("INSERT INTO schema_version VALUES (?)", (sql.stem,))


@contextmanager
def session() -> Iterator[sqlite3.Connection]:
    from .dbmetrics import QUERY_SECONDS

    conn = connect()
    try:
        with QUERY_SECONDS.time(), conn:
            yield conn
    finally:
        conn.close()
