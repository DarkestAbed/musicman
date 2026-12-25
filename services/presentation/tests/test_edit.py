import json

import httpx


def _edit_payload(rec, root="incoming"):
    f = rec(1, rel="AA/Al/01 - Song.mp3" if root == "music" else "a.mp3") | {"root": root}
    return {"file": f, "current": {"title": "SONG", "artist": "A", "album": "Al", "track_no": 1,
                                   "compilation": False, "artists": []},
            "suggestions": [
                {"id": 7, "file_id": 1, "source": "cleanup", "fields": {"title": "Song"}, "candidates": None,
                 "state": "pending"},
                {"id": 8, "file_id": 1, "source": "musicbrainz",
                 "fields": {"title": "Song (Remastered)", "album_artist": "AA", "cover_url": "https://c/x.jpg"},
                 "candidates": [{"id": "rel-1", "title": "Al", "artist": "AA", "date": "2001", "score": 1.0,
                                 "selected": True},
                                {"id": "rel-2", "title": "Al (Deluxe)", "artist": "AA", "date": "2005",
                                 "score": 0.8, "selected": False}], "state": "pending"}]}


def test_edit_shows_current_and_suggested_columns(client, bus, rec):
    bus.get("/files/1/edit").mock(return_value=httpx.Response(200, json=_edit_payload(rec)))
    r = client.get("/edit", params={"ids": "1"})
    assert r.status_code == 200
    assert "SONG" in r.text and 'value="Song (Remastered)"' in r.text  # online match beats cleanup
    assert 'value="AA"' in r.text and "https://c/x.jpg" in r.text
    assert "Al (Deluxe)" in r.text and 'value="rel-2"' in r.text


def test_save_sends_fields_cover_and_accepted(client, bus, rec):
    bus.get("/files/1").mock(return_value=httpx.Response(200, json=rec(1)))
    bus.get("/files/1/edit").mock(return_value=httpx.Response(200, json=_edit_payload(rec)))
    put = bus.put("/files/1/tags").mock(return_value=httpx.Response(200, json=rec(1)))
    r = client.post("/edit/1/save", data={"title": "Song", "artist": "A", "album": "Al", "track_no": "1",
                                          "use_cover": "8"})
    assert r.status_code == 200 and "Saved" in r.text
    body = json.loads(put.calls[0].request.content)
    assert body["fields"]["title"] == "Song" and body["fields"]["track_no"] == 1
    assert body["fields"]["genre"] is None and body["cover_from"] == "suggestion:8"
    assert sorted(body["accepted_suggestion_ids"]) == [7, 8]


def test_edit_library_file_shows_new_path_confirmation(client, bus, rec):
    bus.get("/files/1").mock(return_value=httpx.Response(200, json=rec(1) | {"root": "music"}))
    bus.post("/files/preview-path").mock(return_value=httpx.Response(200, json={
        "current_path": "AA/Al/01 - Song.mp3", "new_path": "AA/New/01 - Song.mp3", "missing": []}))
    put = bus.put("/files/1/tags").mock(return_value=httpx.Response(200, json=rec(1)))
    r = client.post("/edit/1/save", data={"title": "Song", "album": "New"})
    assert "Will move to" in r.text and "AA/New/01 - Song.mp3" in r.text and not put.called
    bus.get("/files/1/edit").mock(return_value=httpx.Response(200, json=_edit_payload(rec, "music")))
    r2 = client.post("/edit/1/save", data={"title": "Song", "album": "New", "confirm": "1"})
    assert put.called and "Saved" in r2.text


def test_batch_edit_mixed_placeholder(client, bus, rec):
    bus.get("/files/1").mock(return_value=httpx.Response(200, json=rec(1, album="X")))
    bus.get("/files/2").mock(return_value=httpx.Response(200, json=rec(2, album="Y")))
    r = client.get("/edit", params=[("ids", "1"), ("ids", "2")])
    assert 'placeholder="(mixed)"' in r.text and 'name="set_album"' in r.text
    assert 'name="set_artist"' in r.text and 'placeholder="A"' in r.text


def test_apply_release_posts_choice(client, bus):
    route = bus.post("/enrich/apply-release").mock(return_value=httpx.Response(200, json={
        "release_id": "rel-2", "mapped": 1, "unmatched": []}))
    r = client.post("/edit/apply-release", data={"ids": "1", "release_id": "rel-2"})
    assert json.loads(route.calls[0].request.content) == {"file_ids": [1], "release_id": "rel-2"}
    assert r.headers.get("HX-Refresh") == "true"
