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


def test_search_migration_backfills_existing_rows(tmp_path):
    from musicman_data.db import MIGRATIONS
    only_first = tmp_path / "m1"
    only_first.mkdir()
    (only_first / "001_init.sql").write_text((MIGRATIONS / "001_init.sql").read_text())
    conn = connect(str(tmp_path / "m.db"))
    migrate(conn, only_first)
    conn.execute("INSERT INTO files (root, rel_path, artist) VALUES ('incoming', 'a.mp3', 'Sigur Rós')")
    conn.commit()
    migrate(conn)
    assert conn.execute("SELECT search FROM files").fetchone()[0] == "sigur ros a.mp3"


def test_search_migration_runs_on_older_sqlite_and_matches_new_rows(tmp_path):
    # concat_ws needs SQLite 3.44; the migration must not depend on it, and must fold like new rows do
    from musicman_data.db import MIGRATIONS
    from musicman_data.routers.files import _derived
    assert "concat_ws" not in (MIGRATIONS / "002_search.sql").read_text()
    folder = tmp_path / "m"
    folder.mkdir()
    (folder / "001_init.sql").write_text((MIGRATIONS / "001_init.sql").read_text())
    conn = connect(str(tmp_path / "m.db"))
    migrate(conn, folder)
    conn.execute("INSERT INTO files (root, rel_path, size, mtime, status, info, tags, title, album) "
                 "VALUES ('music', 'Ó/x.mp3', 1, 1, 'library', '{}', '{}', 'Canción', 'Al')")
    (folder / "002_search.sql").write_text((MIGRATIONS / "002_search.sql").read_text())
    migrate(conn, folder)
    got = conn.execute("SELECT search FROM files").fetchone()[0]
    assert got == _derived({}, {"title": "Canción", "album": "Al"}, "Ó/x.mp3")["search"]
