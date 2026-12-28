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


def _view(rec, i, sugs=(), **tags):
    r = rec(i, **tags)
    return {"file": r, "current": r["tags"], "suggestions": list(sugs)}


def test_batch_edit_mixed_placeholder(client, bus, rec):
    bus.get("/files/1/edit").mock(return_value=httpx.Response(200, json=_view(rec, 1, album="X")))
    bus.get("/files/2/edit").mock(return_value=httpx.Response(200, json=_view(rec, 2, album="Y")))
    r = client.get("/edit", params=[("ids", "1"), ("ids", "2")])
    assert 'placeholder="(mixed)"' in r.text and 'name="set_album"' in r.text
    assert 'name="set_artist"' in r.text and 'placeholder="A"' in r.text


def test_apply_release_posts_choice(client, bus):
    route = bus.post("/enrich/apply-release").mock(return_value=httpx.Response(200, json={
        "release_id": "rel-2", "mapped": 1, "unmatched": []}))
    r = client.post("/edit/apply-release", data={"ids": "1", "release_id": "rel-2"})
    assert json.loads(route.calls[0].request.content) == {"file_ids": [1], "release_id": "rel-2"}
    assert r.headers.get("HX-Refresh") == "true"


def test_musicbrainz_ids_are_shown_and_only_saved_from_the_form(client, bus, rec):
    payload = _edit_payload(rec)
    payload["suggestions"][1]["fields"]["mb_recording_id"] = "rec-guess"
    bus.get("/files/1/edit").mock(return_value=httpx.Response(200, json=payload))
    r = client.get("/edit", params={"ids": "1"})
    assert 'name="mb_recording_id"' in r.text and 'value="rec-guess"' in r.text
    bus.get("/files/1").mock(return_value=httpx.Response(200, json=rec(1)))
    put = bus.put("/files/1/tags").mock(return_value=httpx.Response(200, json=rec(1)))
    client.post("/edit/1/save", data={"title": "Song", "mb_recording_id": ""})  # owner cleared the guess
    assert json.loads(put.calls[0].request.content)["fields"].get("mb_recording_id") is None


def test_single_file_recording_candidates_get_a_picker(client, bus, rec):
    payload = _edit_payload(rec)
    payload["suggestions"][1]["candidates"] = [
        {"score": 0.9, "fields": {"title": "Song", "artist": "A", "album": "Al"}},
        {"score": 0.7, "fields": {"title": "Song (Live)", "artist": "A", "album": "Live"}}]
    bus.get("/files/1/edit").mock(return_value=httpx.Response(200, json=payload))
    r = client.get("/edit", params={"ids": "1"})
    assert "Song (Live)" in r.text and 'hx-post="/edit/1/pick"' in r.text
    pick = bus.post("/enrich/pick").mock(return_value=httpx.Response(200, json={"ok": True}))
    r2 = client.post("/edit/1/pick", data={"suggestion_id": "8", "index": "1"})
    assert json.loads(pick.calls[0].request.content) == {"suggestion_id": 8, "index": 1}
    assert r2.headers.get("HX-Refresh") == "true"


def test_album_picker_applies_to_every_file_of_the_album(client, bus, rec):
    payload = _edit_payload(rec)
    for c in payload["suggestions"][1]["candidates"]:
        c["file_ids"] = [1, 2, 3]
    bus.get("/files/1/edit").mock(return_value=httpx.Response(200, json=payload))
    r = client.get("/edit", params={"ids": "1"})
    assert 'value="1,2,3" name="ids"' in r.text


def test_batch_edit_reviews_suggestions_side_by_side(client, bus, rec, nd, sse):
    sug = {"id": 9, "file_id": 1, "source": "musicbrainz", "state": "pending", "candidates": None,
           "fields": {"title": "Real Title", "album": "Real Album"}}
    bus.get("/files/1/edit").mock(return_value=httpx.Response(200, json=_view(rec, 1, [sug], title="raw")))
    bus.get("/files/2/edit").mock(return_value=httpx.Response(200, json=_view(rec, 2)))
    r = client.get("/edit", params=[("ids", "1"), ("ids", "2")])
    assert "Real Title" in r.text and "Real Album" in r.text and 'value="accept"' in r.text
    route = bus.post("/files/tags/accept").mock(return_value=httpx.Response(200, text=nd(
        {"type": "summary", "done": 2, "failed": 0, "failures": []})))
    started = client.post("/batch/start", data={"action": "accept", "ids": ["1", "2"]})
    token = started.text.split('sse-connect="/batch/stream/')[1].split('"')[0]
    client.get(f"/batch/stream/{token}")
    assert json.loads(route.calls[0].request.content) == {"file_ids": [1, 2]}


def test_untaggable_file_explains_why_and_offers_no_save(client, bus, rec):
    payload = _edit_payload(rec) | {"taggable": False}
    payload["file"] = payload["file"] | {"rel_path": "a.aac"}
    bus.get("/files/1/edit").mock(return_value=httpx.Response(200, json=payload))
    r = client.get("/edit", params={"ids": "1"})
    assert "can&#x27;t hold tags" in r.text or "can't hold tags" in r.text
    assert ".m4a" in r.text and "Save tags" not in r.text
