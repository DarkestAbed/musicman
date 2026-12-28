from musicman_business.tags.cleanup import cleanup_suggestions
from musicman_business.tags.io import read_tags, write_tags
from musicman_business.tags.model import TagFields as T

GOOD = {"title": "Song", "artist": "A", "album_artist": "AA", "album": "Al", "track_no": 1}


def test_cleanup_trim_and_fill_album_artist():
    assert cleanup_suggestions(T(title="  Song  ", artist="Band", album="Al  bum")) == \
        {"title": "Song", "album_artist": "Band", "album": "Al bum"}


def test_cleanup_caps_to_title():
    s = cleanup_suggestions(T(title="THE SUN OF THE DAY", artist="the big band", album_artist="X"))
    assert s == {"title": "The Sun of the Day", "artist": "The Big Band"}


def test_cleanup_keeps_mixed_case():
    assert cleanup_suggestions(T(title="iPhone Blues", artist="AC/DC", album_artist="AC/DC")) == {}


def test_cleanup_leaves_good_tags_empty_dict():
    assert cleanup_suggestions(T(**GOOD)) == {}


def _file(client, audio_samples, roots, root="incoming", rel="x.mp3", **tags):
    p = audio_samples("x.mp3", dest_dir=roots.path(root), as_name=rel)
    write_tags(p, T(**(GOOD | tags)))
    client.post(f"/scan/{root}")
    rec = next(f for f in client.get("/files", params={"root": root}).json()["items"] if f["rel_path"] == rel)
    return rec["id"], p


def test_edit_view_creates_cleanup_suggestion(client, audio_samples, roots):
    fid, _ = _file(client, audio_samples, roots, title="SONG")
    v = client.get(f"/files/{fid}/edit").json()
    assert v["current"]["title"] == "SONG"
    assert [s["fields"] for s in v["suggestions"] if s["source"] == "cleanup"] == [{"title": "Song"}]


def test_save_writes_file_and_record(client, audio_samples, roots):
    fid, p = _file(client, audio_samples, roots, title="SONG")
    sid = client.get(f"/files/{fid}/edit").json()["suggestions"][0]["id"]
    r = client.put(f"/files/{fid}/tags", json={"fields": GOOD | {"title": "Song", "genre": "Pop"},
                                                "accepted_suggestion_ids": [sid]})
    assert r.status_code == 200, r.text
    assert read_tags(p).genre == "Pop" and r.json()["tags"]["genre"] == "Pop"
    assert client.get(f"/files/{fid}/edit").json()["suggestions"] == []
    assert client.get("/activity", params={"action": "tag_write"}).json()["total"] == 1


def test_library_save_repaths(client, audio_samples, roots):
    fid, p = _file(client, audio_samples, roots, root="music", rel="AA/Al/01 - Song.mp3")
    r = client.put(f"/files/{fid}/tags", json={"fields": GOOD | {"album": "Renamed"}})
    assert r.status_code == 200, r.text
    new = roots.path("music") / "AA" / "Renamed" / "01 - Song.mp3"
    assert new.is_file() and not p.exists() and not (roots.path("music") / "AA" / "Al").exists()
    assert r.json()["rel_path"] == "AA/Renamed/01 - Song.mp3"


def test_library_save_refused_when_target_taken(client, audio_samples, roots):
    fid, p = _file(client, audio_samples, roots, root="music", rel="AA/Al/01 - Song.mp3")
    other = roots.path("music") / "AA" / "Other" / "01 - Song.mp3"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"x")
    r = client.put(f"/files/{fid}/tags", json={"fields": GOOD | {"album": "Other"}})
    assert r.status_code == 409 and r.json()["error"]["kind"] == "target_exists"
    assert read_tags(p).album == "Al"  # nothing written


def test_library_save_missing_required_refused(client, audio_samples, roots):
    fid, _p = _file(client, audio_samples, roots, root="music", rel="AA/Al/01 - Song.mp3")
    r = client.put(f"/files/{fid}/tags", json={"fields": GOOD | {"album": None}})
    assert r.status_code == 422 and r.json()["error"]["kind"] == "missing_tags"


def test_preview_path_shows_new_path(client, audio_samples, roots):
    fid, _ = _file(client, audio_samples, roots, root="music", rel="AA/Al/01 - Song.mp3")
    r = client.post("/files/preview-path", json={"file_id": fid, "fields": GOOD | {"title": "New"}}).json()
    assert r == {"current_path": "AA/Al/01 - Song.mp3", "new_path": "AA/Al/01 - New.mp3", "missing": []}
    same = client.post("/files/preview-path", json={"file_id": fid, "fields": GOOD}).json()
    assert same["new_path"] is None


def test_batch_set_album_artist(client, audio_samples, roots, lines):
    ids = [_file(client, audio_samples, roots, rel=f"{i}.mp3", title=f"S{i}")[0] for i in range(3)]
    out = lines(client.post("/files/tags/batch", json={"file_ids": ids, "set": {"album_artist": "New AA"}}))
    assert out[-1]["done"] == 3
    for fid in ids:
        rec = client.get(f"/files/{fid}").json()
        assert rec["tags"]["album_artist"] == "New AA" and rec["tags"]["title"].startswith("S")


def test_editing_a_compilation_track_keeps_it_in_various_artists():
    from musicman_business.editing import planned_library_path
    rec = {"root": "music", "rel_path": "Various Artists/Greatest Hits/01 - Song.mp3"}
    fields = T(title="Song", artist="P", album="Greatest Hits", track_no=1, genre="Pop")
    assert planned_library_path(rec, fields, ".mp3") is None


def test_edit_view_says_whether_the_file_can_hold_tags(client, audio_samples, roots):
    audio_samples("x.aac", dest_dir=roots.path("incoming"))
    fid, _ = _file(client, audio_samples, roots)
    client.post("/scan/incoming")
    items = {f["rel_path"]: f["id"] for f in client.get("/files", params={"root": "incoming"}).json()["items"]}
    assert client.get(f"/files/{fid}/edit").json()["taggable"] is True
    assert client.get(f"/files/{items['x.aac']}/edit").json()["taggable"] is False
