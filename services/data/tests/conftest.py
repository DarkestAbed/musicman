import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    from musicman_data.main import build_app
    with TestClient(build_app(), raise_server_exceptions=False) as c:
        yield c


def _file_payload(rel="a.mp3", root="incoming", **over):
    base = {
        "root": root, "rel_path": rel, "size": 100, "mtime": 1.5,
        "info": {"format": "mp3", "codec": "mp3", "lossless": False, "bitrate": 320000,
                 "sample_rate": 44100, "bit_depth": None, "duration": 200.0, "has_cover": False},
        "tags": {"title": "T", "artist": "A", "album": "Al", "album_artist": "The Beatles"},
    }
    base.update(over)
    return base


@pytest.fixture
def file_payload():
    return _file_payload
