import sqlite3

import pytest
from musicman_data.db import connect, migrate


def _tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def test_a_failing_migration_leaves_no_trace(tmp_path):
    # executescript commits statement by statement; a migration must apply completely or not at all
    folder = tmp_path / "migrations"
    folder.mkdir()
    (folder / "001_ok.sql").write_text("CREATE TABLE a (x INTEGER);")
    (folder / "002_broken.sql").write_text("CREATE TABLE b (x INTEGER);\nINSERT INTO nowhere VALUES (1);")
    conn = connect(str(tmp_path / "m.db"))
    with pytest.raises(sqlite3.Error):
        migrate(conn, folder)
    assert "a" in _tables(conn) and "b" not in _tables(conn)
    assert [r[0] for r in conn.execute("SELECT version FROM schema_version")] == ["001_ok"]


def test_migrations_run_once(tmp_path):
    conn = connect(str(tmp_path / "m.db"))
    migrate(conn)
    migrate(conn)
    assert "files" in _tables(conn)
