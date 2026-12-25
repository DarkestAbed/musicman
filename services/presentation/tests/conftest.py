import json

import pytest
import respx
from fastapi.testclient import TestClient

B = "http://business"


@pytest.fixture
def bus():
    with respx.mock(base_url=B, assert_all_called=False) as r:
        yield r


@pytest.fixture
def client(bus):
    from musicman_presentation.main import build_app
    with TestClient(build_app(B), raise_server_exceptions=False) as c:
        yield c


def file_rec(i, rel="a.mp3", status="new", **tags):
    return {"id": i, "root": "incoming", "rel_path": rel, "status": status,
            "info": {"format": "flac", "codec": "flac", "lossless": True, "bitrate": None, "sample_rate": 96000,
                     "bit_depth": 24, "duration": 200.0, "has_cover": False},
            "tags": {"title": "Song", "artist": "A", "album": "Al"} | tags}


@pytest.fixture
def rec():
    return file_rec


def ndjson(*objs):
    return "".join(json.dumps(o) + "\n" for o in objs)


@pytest.fixture
def nd():
    return ndjson


def sse_events(text: str) -> list[tuple[str, str]]:
    events, name, data = [], "message", []
    for line in text.splitlines():
        if line.startswith("event:"):
            name = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif not line.strip() and data:
            events.append((name, "\n".join(data)))
            name, data = "message", []
    return events


@pytest.fixture
def sse():
    return sse_events
