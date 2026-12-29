"""Copy to a drive: destination picker, new folder, preview, and the copy batch."""
import json

import httpx
from musicman_presentation.pages.copy import selection_from_form
from starlette.datastructures import QueryParams

ROOTS = [{"name": n, "label": n, "writable": True} for n in ("incoming", "music", "removed", "media", "target:backup")]
PREVIEW = {"tracks": 57, "bytes_total": 2_100_000_000, "bytes_to_copy": 2_000_000_000, "skipped": 3, "older": 1,
           "conflicts": 0, "free": 11_400_000_000}


def _mock(bus, listing=None, preview=None):
    bus.get("/fs/roots").mock(return_value=httpx.Response(200, json=ROOTS))
    bus.get("/fs/list").mock(return_value=httpx.Response(200, json=listing or {
        "root": "media", "path": "", "dirs": ["KINGSTON"], "files": []}))
    return bus.post("/library/copy/preview").mock(return_value=preview or httpx.Response(200, json=PREVIEW))


def test_picker_lists_only_copy_destinations_and_browses(client, bus):
    _mock(bus)
    r = client.get("/copy", params={"ids": "4"})
    assert 'value="media"' in r.text and 'value="target:backup"' in r.text
    assert 'value="incoming"' not in r.text and 'value="music"' not in r.text and 'value="removed"' not in r.text
    assert "dest_path=KINGSTON" in r.text and "ids=4" in r.text   # the folder link keeps the selection


def test_picker_shows_preview_and_free_space(client, bus):
    route = _mock(bus)
    r = client.get("/copy", params={"ids": "4", "dest_root": "media", "dest_path": "KINGSTON"})
    body = json.loads(route.calls[0].request.content)
    assert body == {"selection": {"file_ids": [4], "albums": [], "album_artists": [], "query": None},
                    "dest_root": "media", "dest_path": "KINGSTON"}
    for text in ("57 tracks", "3 already there", "1 older version", "11.4 GB free", "Copy here"):
        assert text in r.text, text


def test_picker_explains_a_folder_that_is_not_a_drive(client, bus):
    _mock(bus, preview=httpx.Response(400, json={"error": {
        "kind": "not_on_a_drive", "message": "That folder isn't on a plugged-in drive.", "detail": None,
        "request_id": "r1"}}))
    r = client.get("/copy", params={"ids": "4", "dest_root": "media", "dest_path": ""})
    assert "isn&#x27;t on a plugged-in drive" in r.text or "isn't on a plugged-in drive" in r.text
    assert "Copy here" not in r.text and "KINGSTON" in r.text   # browsing still works


def test_new_folder_posts_mkdir_and_opens_it(client, bus):
    route = bus.post("/fs/mkdir").mock(return_value=httpx.Response(200, json={"root": "media",
                                                                               "path": "KINGSTON/MUSIC"}))
    r = client.post("/copy/mkdir", data={"ids": "4", "dest_root": "media", "dest_path": "KINGSTON",
                                         "name": "MUSIC"}, follow_redirects=False)
    assert json.loads(route.calls[0].request.content) == {"root": "media", "path": "KINGSTON", "name": "MUSIC"}
    assert r.status_code == 303 and "dest_path=KINGSTON%2FMUSIC" in r.headers["location"]
    assert "ids=4" in r.headers["location"]


def test_copy_here_starts_the_copy_library_batch(client):
    r = client.post("/batch/start", data={"action": "copy-library", "ids": ["4"], "dest_root": "media",
                                           "dest_path": "KINGSTON/MUSIC", "count": "1"})
    assert "sse-connect" in r.text


def test_copy_without_a_selection_says_so(client):
    r = client.post("/batch/start", data={"action": "copy-library", "dest_root": "media", "dest_path": "K"})
    assert "Select at least one" in r.text


def test_selection_from_form_handles_all_kinds():
    form = QueryParams([("ids", "4"), ("ids", "x"), ("album_artist_sel", "AC/DC"),
                        ("album_sel", '["AA", "Al"]'), ("album_sel", "not json"), ("all_matches", "1"),
                        ("q", "beat"), ("scope_album_artist", "AA")])
    assert selection_from_form(form) == {
        "file_ids": [4], "album_artists": ["AC/DC"], "albums": [{"album_artist": "AA", "album": "Al"}],
        "query": {"q": "beat", "album_artist": "AA", "album": None}}
    assert selection_from_form(QueryParams([("ids", "4")]))["query"] is None


def test_copy_summary_separates_counts_and_lists_older_versions():
    from fasthtml.common import to_xml
    from musicman_presentation.components.progress import summary_view
    html = to_xml(summary_view({"done": 3, "failed": 0, "failures": [], "copied": 1, "skipped": 1,
                                "older": ["AA/Al/02 - Two.mp3"]}))
    assert "1 copied" in html and "1 already there" in html and "1 older version" in html
    assert "AA/Al/02 - Two.mp3" in html


def test_preview_mentions_missing_library_files():
    from fasthtml.common import to_xml
    from musicman_presentation.pages.copy import _summary
    html = to_xml(_summary({"tracks": 2, "bytes_total": 10, "bytes_to_copy": 5, "skipped": 0, "older": 0,
                            "conflicts": 0, "missing": 1, "free": 100}))
    assert "1 missing from the library folder" in html


def test_preview_mentions_refused_tracks():
    from fasthtml.common import to_xml
    from musicman_presentation.pages.copy import _summary
    html = to_xml(_summary({"tracks": 2, "bytes_total": 10, "bytes_to_copy": 5, "skipped": 0, "older": 0,
                            "conflicts": 0, "missing": 0, "refused": 1, "free": 100}))
    assert "1 outside the library folder (not copied)" in html
