"""SQLite access. One short-lived connection per request; WAL so reads don't block writes."""
import os
import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = Path(__file__).parent / "migrations"


def fold(s: str | None) -> str | None:
    """Text for search: case-folded beyond ASCII (Ó = ó) and without accents (ó = o)."""
    if s is None:
        return None
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c))


def search_text(*parts: str | None) -> str:
    """The folded text the search box matches: the given fields that are set, joined by spaces."""
    return fold(" ".join(p for p in parts if p))


def db_path() -> str:
    return os.environ.get("DB_PATH", "/data/musicman.db")


def connect(path: str | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or db_path(), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.create_function("fold", 1, fold, deterministic=True)
    conn.create_function("search_text", -1, search_text, deterministic=True)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def migrate(conn: sqlite3.Connection, folder: Path = MIGRATIONS) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version TEXT PRIMARY KEY)")
    done = {r[0] for r in conn.execute("SELECT version FROM schema_version")}
    for sql in sorted(folder.glob("*.sql")):
        if sql.stem in done:
            continue
        # One explicit transaction per migration: executescript would otherwise commit statement by statement
        version = sql.stem.replace("'", "''")
        try:
            conn.executescript(f"BEGIN;\n{sql.read_text()}\n;INSERT INTO schema_version VALUES ('{version}');\nCOMMIT;")
        except sqlite3.Error:
            if conn.in_transaction:
                conn.rollback()
            raise


@contextmanager
def session() -> Iterator[sqlite3.Connection]:
    from .dbmetrics import QUERY_SECONDS

    conn = connect()
    try:
        with QUERY_SECONDS.time(), conn:
            yield conn
    finally:
        conn.close()
