import pytest
from musicman_business.config import Settings
from musicman_business.paths import Roots


@pytest.fixture
def settings(tmp_path):
    for d in ("incoming", "music", "removed", "media", "targets"):
        (tmp_path / d).mkdir()
    return Settings(incoming_dir=tmp_path / "incoming", music_dir=tmp_path / "music",
                    removed_dir=tmp_path / "removed", media_dir=tmp_path / "media",
                    targets_dir=tmp_path / "targets", mb_contact="test@example.invalid")


@pytest.fixture
def roots(settings):
    return Roots(settings)


@pytest.fixture
def data(tmp_path, monkeypatch):
    """A real data service, in-process, on a temp SQLite file."""
    import httpx
    from musicman_business.dataclient import DataClient
    from musicman_data.main import build_app as build_data
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data.db"))
    return DataClient("http://data", transport=httpx.ASGITransport(app=build_data()))


@pytest.fixture
def client(settings, data):
    from fastapi.testclient import TestClient
    from musicman_business.main import build_app
    with TestClient(build_app(settings=settings, data=data), raise_server_exceptions=False) as c:
        yield c


def ndjson(response):
    import json
    return [json.loads(x) for x in response.text.splitlines() if x.strip()]


@pytest.fixture
def lines():
    return ndjson


_SAMPLES = {
    "x.mp3": ["-c:a", "libmp3lame", "-b:a", "320k"],
    "x_128.mp3": ["-c:a", "libmp3lame", "-b:a", "128k"],
    "x.m4a": ["-c:a", "aac", "-b:a", "256k"],
    "x.flac": ["-c:a", "flac", "-sample_fmt", "s16", "-ar", "44100"],
    "x24.flac": ["-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24", "-ar", "96000"],
    "x.ogg": ["-c:a", "libvorbis", "-q:a", "5"],
    "x.opus": ["-c:a", "libopus", "-b:a", "128k"],
    "x.wav": ["-c:a", "pcm_s16le"],
    "x.wma": ["-c:a", "wmav2", "-b:a", "192k"],
    "x.aac": ["-c:a", "aac", "-b:a", "128k", "-f", "adts"],   # raw AAC: audio frames, no tag container
}


@pytest.fixture(scope="session")
def _sample_cache(tmp_path_factory):
    import subprocess
    d = tmp_path_factory.mktemp("samples")
    for name, args in _SAMPLES.items():
        subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                        "-ac", "2", *args, "-map_metadata", "-1", str(d / name)], check=True)
    return d


@pytest.fixture
def audio_samples(_sample_cache, tmp_path):
    """Return a fresh, writable copy of a generated sample file."""
    import shutil

    def get(name: str, dest_dir=None, as_name=None):
        dest = (dest_dir or tmp_path) / (as_name or name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(_sample_cache / name, dest)
        return dest
    return get


@pytest.fixture
def fsynced(monkeypatch):
    """Spy on os.fsync: the set of inodes flushed to disk (files and folders) during the test."""
    import os
    real = os.fsync
    seen: set[int] = set()

    def spy(fd):
        seen.add(os.fstat(fd).st_ino)
        return real(fd)
    monkeypatch.setattr(os, "fsync", spy)
    return seen


@pytest.fixture
def on_drive(monkeypatch):
    """Pretend every folder below the media root is a mounted drive (tests run on one filesystem)."""
    from musicman_business import copyout
    monkeypatch.setattr(copyout, "on_a_drive", lambda folder, media_root: folder.resolve() != media_root.resolve())
