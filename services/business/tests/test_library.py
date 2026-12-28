from musicman_business.tags.io import write_tags
from musicman_business.tags.model import TagFields

GOOD = {"title": "Song", "artist": "A", "album_artist": "AA", "album": "Al", "track_no": 1}


def _incoming(client, audio_samples, roots, rel="dl/x.mp3", name="x.mp3", **tags):
    p = audio_samples(name, dest_dir=roots.path("incoming"), as_name=rel)
    write_tags(p, TagFields(**(GOOD | tags)))
    client.post("/scan/incoming")
    rec = next(f for f in client.get("/files", params={"root": "incoming"}).json()["items"] if f["rel_path"] == rel)
    return rec["id"], p


def test_move_to_library_stream(client, audio_samples, roots, lines):
    fid, src = _incoming(client, audio_samples, roots)
    (src.parent / "x.lrc").write_text("la")
    out = lines(client.post("/library/move", json={"file_ids": [fid]}))
    assert out[0]["ok"] and out[-1]["done"] == 1
    dst = roots.path("music") / "AA" / "Al" / "01 - Song.mp3"
    assert dst.is_file() and (dst.parent / "01 - Song.lrc").exists() and not src.exists()
    assert not (roots.path("incoming") / "dl").exists()  # emptied folder pruned
    rec = client.get(f"/files/{fid}").json()
    assert rec["root"] == "music" and rec["rel_path"] == "AA/Al/01 - Song.mp3" and rec["status"] == "library"
    acts = client.get("/activity", params={"action": "move_to_library"}).json()["items"]
    assert acts[0]["outcome"] == "ok" and acts[0]["dst"] == "music/AA/Al/01 - Song.mp3"


def test_move_missing_tags_is_row_error(client, audio_samples, roots, lines):
    fid, src = _incoming(client, audio_samples, roots, album=None)
    out = lines(client.post("/library/move", json={"file_ids": [fid]}))
    assert out[0]["error"]["kind"] == "missing_tags" and src.exists()


def test_move_clash_creates_duplicate_group(client, audio_samples, roots, lines):
    lib = audio_samples("x_128.mp3", dest_dir=roots.path("music"), as_name="AA/Al/01 - Song.mp3")
    write_tags(lib, TagFields(**GOOD))
    client.post("/scan/music")
    fid, src = _incoming(client, audio_samples, roots, name="x.mp3", rel="x.mp3")
    out = lines(client.post("/library/move", json={"file_ids": [fid]}))
    assert out[0]["error"]["kind"] == "duplicate" and src.exists() and lib.exists()
    groups = client.get("/duplicates").json()
    assert len(groups) == 1 and fid in [m["file_id"] for m in groups[0]["members"]]
    assert client.get(f"/files/{fid}").json()["status"] == "duplicate"


def test_compilation_batch_goes_to_various_artists(client, audio_samples, roots, lines):
    a, _ = _incoming(client, audio_samples, roots, rel="a.mp3", album_artist=None, artist="X", album="Hits")
    b, _ = _incoming(client, audio_samples, roots, rel="b.mp3", album_artist=None, artist="Y", album="Hits",
                     track_no=2)
    lines(client.post("/library/move", json={"file_ids": [a, b]}))
    assert (roots.path("music") / "Various Artists" / "Hits" / "01 - Song.mp3").exists()
    assert (roots.path("music") / "Various Artists" / "Hits" / "02 - Song.mp3").exists()


def test_remove_then_restore_roundtrip(client, audio_samples, roots, lines):
    fid, src = _incoming(client, audio_samples, roots)
    out = lines(client.post("/files/remove", json={"file_ids": [fid]}))
    assert out[-1]["done"] == 1 and not src.exists()
    removed = roots.path("removed") / "incoming" / "dl" / "x.mp3"
    assert removed.is_file()
    rec = client.get(f"/files/{fid}").json()
    assert (rec["root"], rec["status"], rec["original_root"], rec["original_rel_path"]) == \
        ("removed", "removed", "incoming", "dl/x.mp3")
    r = client.post(f"/files/{fid}/restore")
    assert r.status_code == 200 and src.is_file() and not removed.exists()
    rec = client.get(f"/files/{fid}").json()
    assert rec["root"] == "incoming" and rec["status"] == "ready" and rec["original_root"] is None


def test_restore_occupied_refused(client, audio_samples, roots, lines):
    fid, src = _incoming(client, audio_samples, roots)
    lines(client.post("/files/remove", json={"file_ids": [fid]}))
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"new file in the way")
    r = client.post(f"/files/{fid}/restore")
    err = r.json()["error"]
    assert r.status_code == 409 and err["kind"] == "restore_conflict"
    assert err["detail"]["path"] == "incoming/dl/x.mp3" and err["detail"]["rename_to"] == "incoming/dl/x (1).mp3"
    assert (roots.path("removed") / "incoming" / "dl" / "x.mp3").exists()
    assert src.read_bytes() == b"new file in the way"


def _removed_with_occupant(client, audio_samples, roots, lines, scan_occupant):
    fid, src = _incoming(client, audio_samples, roots)
    lines(client.post("/files/remove", json={"file_ids": [fid]}))
    other = audio_samples("x.mp3", dest_dir=src.parent)              # a different file now sits at the path
    write_tags(other, TagFields(title="Someone else"))
    occupant = src.read_bytes()
    if scan_occupant:
        client.post("/scan/incoming")
    return fid, src, occupant


def test_restore_with_rename_keeps_both_files(client, audio_samples, roots, lines):
    fid, src, occupant = _removed_with_occupant(client, audio_samples, roots, lines, scan_occupant=True)
    r = client.post(f"/files/{fid}/restore", json={"on_conflict": "rename"})
    assert r.status_code == 200, r.text
    assert r.json()["rel_path"] == "dl/x (1).mp3" and (src.parent / "x (1).mp3").is_file()
    assert src.read_bytes() == occupant


def test_restore_with_replace_sends_the_occupant_to_removed(client, audio_samples, roots, lines):
    fid, src, occupant = _removed_with_occupant(client, audio_samples, roots, lines, scan_occupant=True)
    r = client.post(f"/files/{fid}/restore", json={"on_conflict": "replace"})
    assert r.status_code == 200, r.text
    assert r.json()["rel_path"] == "dl/x.mp3" and src.read_bytes() != occupant
    gone = client.get("/files", params={"root": "removed"}).json()["items"]
    assert [(g["original_rel_path"], g["status"]) for g in gone] == [("dl/x.mp3", "removed")]
    assert (roots.path("removed") / gone[0]["rel_path"]).read_bytes() == occupant


def test_replace_also_keeps_an_occupant_that_was_never_scanned(client, audio_samples, roots, lines):
    fid, _, occupant = _removed_with_occupant(client, audio_samples, roots, lines, scan_occupant=False)
    assert client.post(f"/files/{fid}/restore", json={"on_conflict": "replace"}).status_code == 200
    gone = client.get("/files", params={"root": "removed"}).json()["items"]
    assert len(gone) == 1 and (roots.path("removed") / gone[0]["rel_path"]).read_bytes() == occupant


def test_restore_rejects_an_unknown_conflict_choice(client, audio_samples, roots, lines):
    fid, _, _ = _removed_with_occupant(client, audio_samples, roots, lines, scan_occupant=True)
    assert client.post(f"/files/{fid}/restore", json={"on_conflict": "overwrite"}).status_code == 422


def test_remove_missing_file_row_error(client, audio_samples, roots, lines):
    fid, src = _incoming(client, audio_samples, roots)
    src.unlink()
    out = lines(client.post("/files/remove", json={"file_ids": [fid]}))
    assert out[0]["error"]["kind"] == "file_missing"
    assert client.get(f"/files/{fid}").json()["status"] == "missing"


def test_clash_group_has_a_suggested_winner(client, audio_samples, roots, lines):
    lib = audio_samples("x_128.mp3", dest_dir=roots.path("music"), as_name="AA/Al/01 - Song.mp3")
    write_tags(lib, TagFields(**GOOD))
    client.post("/scan/music")
    fid, _ = _incoming(client, audio_samples, roots, name="x.mp3", rel="x.mp3")
    lines(client.post("/library/move", json={"file_ids": [fid]}))
    members = client.get("/duplicates").json()[0]["members"]
    winner = [m for m in members if m["suggested_winner"]]
    assert [m["file_id"] for m in winner] == [fid] and winner[0]["reason"]


def test_library_albums_lists_album_artists_and_albums(client, audio_samples, roots):
    p = audio_samples("x.mp3", dest_dir=roots.path("music"), as_name="AA/Al/01 - Song.mp3")
    write_tags(p, TagFields(**GOOD))
    client.post("/scan/music")
    assert client.get("/library/albums").json() == [{"album_artist": "AA", "album": "Al", "tracks": 1}]


def test_replace_also_works_when_the_occupant_is_unreadable(client, audio_samples, roots, lines):
    fid, src = _incoming(client, audio_samples, roots)
    lines(client.post("/files/remove", json={"file_ids": [fid]}))
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"\x00junk" * 50)
    assert client.post(f"/files/{fid}/restore", json={"on_conflict": "replace"}).status_code == 200
    gone = client.get("/files", params={"root": "removed"}).json()["items"]
    assert len(gone) == 1 and (roots.path("removed") / gone[0]["rel_path"]).read_bytes() == b"\x00junk" * 50
