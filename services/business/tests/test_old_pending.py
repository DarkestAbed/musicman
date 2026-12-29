"""The old pending-fixes list (.docs/pending-fixes.md): items 12, 13, 14, 19, 22, 23."""
from musicman_business.tags.io import write_tags
from musicman_business.tags.model import TagFields

GOOD = {"title": "Song", "artist": "A", "album_artist": "AA", "album": "Al", "track_no": 1}


def _put(audio_samples, roots, root, rel, sample="x.mp3", **tags):
    p = audio_samples(sample, dest_dir=roots.path(root), as_name=rel)
    write_tags(p, TagFields(**(GOOD | tags)))
    return p


def _ids(client, root):
    return {f["rel_path"]: f["id"] for f in client.get("/files", params={"root": root, "limit": 1000}).json()["items"]}


def _items(out):
    return [r for r in out if r["type"] == "item"]


# 12: the same track with another extension is caught when moving, not later by duplicate detection

def test_same_track_with_another_extension_is_flagged_on_move(client, audio_samples, roots, lines):
    _put(audio_samples, roots, "music", "AA/Al/01 - Song.flac", sample="x.flac")
    q = _put(audio_samples, roots, "incoming", "s.mp3")
    client.post("/scan/music")
    client.post("/scan/incoming")
    fid = _ids(client, "incoming")["s.mp3"]
    row = _items(lines(client.post("/library/move", json={"file_ids": [fid]})))[0]
    assert not row["ok"] and row["error"]["kind"] == "duplicate" and "01 - Song.flac" in row["message"]
    assert q.exists() and not (roots.path("music") / "AA/Al/01 - Song.mp3").exists()
    assert len(client.get("/duplicates").json()) == 1
    assert client.get(f"/files/{fid}").json()["status"] == "duplicate"


# 13: a file another task moved meanwhile gets a clear message and isn't marked missing

def test_a_file_moved_by_another_task_gets_a_clear_message(client, audio_samples, roots):
    from musicman_business.scanner import require_file
    from musicman_common.errors import AppError
    _put(audio_samples, roots, "incoming", "a.mp3")
    client.post("/scan/incoming")
    fid = _ids(client, "incoming")["a.mp3"]
    stale = client.get(f"/files/{fid}").json()
    client.post("/fs/move", json={"root": "incoming", "path": "a.mp3", "to_root": "incoming", "to_path": "sub"})
    deps = client.app.state.deps
    try:
        client.portal.call(require_file, deps, stale)
        raise AssertionError("expected an error")
    except AppError as exc:
        assert exc.kind == "moved_meanwhile" and "incoming/sub/a.mp3" in exc.message
    assert client.get(f"/files/{fid}").json()["status"] != "missing"


# 14: a rescan the owner asked for is history even when it found nothing

def test_a_requested_rescan_is_logged_even_when_empty(client, lines):
    lines(client.post("/scan/incoming", params={"manual": "true"}))
    acts = client.get("/activity", params={"action": "scan"}).json()["items"]
    assert any(a["src"] == "incoming (0 read, 0 failed)" for a in acts), acts


def test_the_automatic_scan_on_opening_incoming_stays_quiet(client, lines):
    lines(client.post("/scan/incoming"))
    assert client.get("/activity", params={"action": "scan"}).json()["items"] == []


# 19: names FAT/exFAT can't hold are cleaned when copying to removable media or a copy target

def test_copy_cleans_names_for_drives(client, roots, lines):
    (roots.settings.targets_dir / "stick").mkdir()
    (roots.path("incoming") / 'Wh?t: "Live"').mkdir()
    (roots.path("incoming") / 'Wh?t: "Live"' / "a|b.mp3").write_bytes(b"x")
    (roots.path("incoming") / "c*d.mp3").write_bytes(b"y")
    out = lines(client.post("/fs/copy", json={"items": [{"root": "incoming", "path": 'Wh?t: "Live"'},
                                                        {"root": "incoming", "path": "c*d.mp3"}],
                                              "to_root": "target:stick", "to_path": ""}))
    assert out[-1]["failed"] == 0, out
    stick = roots.settings.targets_dir / "stick"
    assert (stick / "Wh_t_ _Live_" / "a_b.mp3").read_bytes() == b"x"
    assert (stick / "c_d.mp3").read_bytes() == b"y"


def test_copy_within_the_server_keeps_names(client, roots, lines):
    (roots.path("incoming") / "c*d.mp3").write_bytes(b"y")
    out = lines(client.post("/fs/copy", json={"items": [{"root": "incoming", "path": "c*d.mp3"}],
                                              "to_root": "incoming", "to_path": "sub"}))
    assert out[-1]["failed"] == 0 and (roots.path("incoming") / "sub" / "c*d.mp3").exists()


# 22: title case leaves stylised names, acronyms and roman numerals alone

def test_title_case_keeps_stylised_names_and_acronyms():
    from musicman_business.tags.cleanup import cleanup_suggestions
    assert "artist" not in cleanup_suggestions(TagFields(artist="deadmau5", album_artist="deadmau5"))
    assert "artist" not in cleanup_suggestions(TagFields(artist="will.i.am", album_artist="will.i.am"))
    assert cleanup_suggestions(TagFields(title="LIVE AT THE BBC"))["title"] == "Live at the BBC"
    assert cleanup_suggestions(TagFields(title="rocky ii"))["title"] == "Rocky II"
    assert cleanup_suggestions(TagFields(title="blink-182 live in the uk"))["title"] == "blink-182 Live in the UK"


# 23: a folder moved across disks reports each file as it goes

def test_folder_move_across_disks_streams_each_file(client, audio_samples, roots, lines, monkeypatch):
    _put(audio_samples, roots, "incoming", "Al/01.mp3")
    _put(audio_samples, roots, "incoming", "Al/02.mp3", title="Two", track_no=2)
    client.post("/scan/incoming")
    monkeypatch.setattr(type(roots), "same_mount", lambda self, a, b: False)
    out = lines(client.post("/fs/move/batch", json={"items": [{"root": "incoming", "path": "Al"}],
                                                    "to_root": "music", "to_path": ""}))
    rows = _items(out)
    assert [r["path"] for r in rows] == ["Al/01.mp3", "Al/02.mp3"] and all(r["ok"] for r in rows), out
    assert (roots.path("music") / "Al/02.mp3").exists() and not (roots.path("incoming") / "Al").exists()
    assert set(_ids(client, "music")) == {"Al/01.mp3", "Al/02.mp3"}


def test_move_batch_moves_single_files_and_same_disk_folders_in_one_row(client, roots, lines):
    (roots.path("incoming") / "F").mkdir()
    (roots.path("incoming") / "F" / "a.mp3").write_bytes(b"a")
    (roots.path("incoming") / "b.mp3").write_bytes(b"b")
    out = lines(client.post("/fs/move/batch", json={"items": [{"root": "incoming", "path": "F"},
                                                              {"root": "incoming", "path": "b.mp3"}],
                                                    "to_root": "incoming", "to_path": "sub"}))
    assert [r["path"] for r in _items(out)] == ["F", "b.mp3"] and out[-1]["failed"] == 0, out
    assert (roots.path("incoming") / "sub/F/a.mp3").exists() and (roots.path("incoming") / "sub/b.mp3").exists()
