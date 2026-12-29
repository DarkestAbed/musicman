"""Copy library music to a drive: destinations, selection, plan, streamed copy."""
import os
import shutil

import pytest
from musicman_business.tags.io import write_tags
from musicman_business.tags.model import TagFields


def test_destination_refuses_library_folders(client):
    for root in ("incoming", "music", "removed"):
        r = client.get("/fs/space", params={"root": root, "path": ""})
        assert r.status_code == 400 and r.json()["error"]["kind"] == "not_a_copy_destination"


def test_media_folder_not_on_a_drive_is_refused(client, roots):
    (roots.path("media") / "KINGSTON").mkdir()          # same filesystem as the media root in tests
    r = client.get("/fs/space", params={"root": "media", "path": "KINGSTON"})
    assert r.status_code == 400 and r.json()["error"]["kind"] == "not_on_a_drive"


def test_the_media_root_itself_is_never_a_drive(client, on_drive):
    r = client.get("/fs/space", params={"root": "media", "path": ""})
    assert r.status_code == 400 and r.json()["error"]["kind"] == "not_on_a_drive"


def test_media_folder_on_a_drive_reports_free_space(client, roots, on_drive):
    (roots.path("media") / "KINGSTON").mkdir()
    r = client.get("/fs/space", params={"root": "media", "path": "KINGSTON"})
    assert r.status_code == 200 and r.json()["free"] > 0


def test_targets_need_no_drive(client, roots):
    (roots.settings.targets_dir / "backup").mkdir()
    assert client.get("/fs/space", params={"root": "target:backup", "path": ""}).status_code == 200


def test_mkdir_creates_one_folder_and_refuses_existing(client, roots, on_drive):
    (roots.path("media") / "K").mkdir()
    r = client.post("/fs/mkdir", json={"root": "media", "path": "K", "name": "MUSIC"})
    assert r.status_code == 200 and r.json() == {"root": "media", "path": "K/MUSIC"}
    assert (roots.path("media") / "K" / "MUSIC").is_dir()
    again = client.post("/fs/mkdir", json={"root": "media", "path": "K", "name": "MUSIC"})
    assert again.status_code == 409


def test_mkdir_name_cannot_escape(client, roots, on_drive):
    (roots.path("media") / "K").mkdir()
    client.post("/fs/mkdir", json={"root": "media", "path": "K", "name": "../../evil"})
    assert not (roots.path("media").parent / "evil").exists()
    assert not (roots.path("media").parent.parent / "evil").exists()


def test_mkdir_refused_outside_copy_destinations(client, roots):
    r = client.post("/fs/mkdir", json={"root": "music", "path": "", "name": "X"})
    assert r.status_code == 400 and not (roots.path("music") / "X").exists()


# ---- selection and plan (preview) ----
DEST = {"dest_root": "media", "dest_path": "K/MUSIC"}


@pytest.fixture
def dest(roots, on_drive):
    d = roots.path("media") / "K" / "MUSIC"
    d.mkdir(parents=True)
    return d


def _lib(audio_samples, roots, rel, **tags):
    p = audio_samples("x.mp3", dest_dir=roots.path("music"), as_name=rel)
    write_tags(p, TagFields(**({"title": "Song", "artist": "AA", "album_artist": "AA", "album": "Al",
                                "track_no": 1} | tags)))
    return p


def _ids(client, root="music"):
    return {f["rel_path"]: f["id"] for f in client.get("/files", params={"root": root, "limit": 1000}).json()["items"]}


def _preview(client, **selection):
    r = client.post("/library/copy/preview", json={"selection": selection, **DEST})
    assert r.status_code == 200, r.text
    return r.json()


def _two_tracks(client, audio_samples, roots):
    _lib(audio_samples, roots, "AA/Al/01 - Song.mp3")
    _lib(audio_samples, roots, "AA/Al/02 - Two.mp3", title="Two", track_no=2)
    client.post("/scan/music")
    return _ids(client)


def test_preview_expands_overlapping_selections_once(client, audio_samples, roots, dest):
    ids = _two_tracks(client, audio_samples, roots)
    p = _preview(client, album_artists=["AA"], albums=[{"album_artist": "AA", "album": "Al"}],
                 file_ids=[ids["AA/Al/01 - Song.mp3"]])
    assert p["tracks"] == 2 and p["bytes_to_copy"] == p["bytes_total"] > 0 and p["skipped"] == 0
    assert p["free"] > 0


def test_preview_finds_odd_names(client, audio_samples, roots, dest):
    _lib(audio_samples, roots, "AC_DC/And Justice for All/01 - Blackened.mp3", title="Blackened",
         artist="AC/DC", album_artist="AC/DC", album="...And Justice for All")
    client.post("/scan/music")
    p = _preview(client, albums=[{"album_artist": "AC/DC", "album": "...And Justice for All"}])
    assert p["tracks"] == 1
    assert _preview(client, album_artists=["AC/DC"])["tracks"] == 1


def test_preview_query_selects_every_match_not_one_page(client, audio_samples, roots, dest):
    for i in range(1, 121):
        _lib(audio_samples, roots, f"Big/Al {i // 20}/{i:03d} - T{i}.mp3", title=f"T{i}", artist="Big",
             album_artist="Big", album=f"Al {i // 20}", track_no=i)
    client.post("/scan/music")
    assert _preview(client, query={"album_artist": "Big"})["tracks"] == 120


def test_non_library_files_are_ignored(client, audio_samples, roots, dest):
    p = audio_samples("x.mp3", dest_dir=roots.path("incoming"), as_name="in.mp3")
    write_tags(p, TagFields(title="In"))
    client.post("/scan/incoming")
    assert _preview(client, file_ids=list(_ids(client, "incoming").values()))["tracks"] == 0


def test_same_size_and_mtime_is_skipped(client, audio_samples, roots, dest):
    ids = _two_tracks(client, audio_samples, roots)
    rel = "AA/Al/01 - Song.mp3"
    (dest / "AA/Al").mkdir(parents=True)
    shutil.copy2(roots.path("music") / rel, dest / rel)
    p = _preview(client, file_ids=[ids[rel]])
    assert p["skipped"] == 1 and p["bytes_to_copy"] == 0


def test_retagged_track_with_same_size_is_older_and_untouched(client, audio_samples, roots, dest):
    ids = _two_tracks(client, audio_samples, roots)
    rel = "AA/Al/01 - Song.mp3"
    (dest / "AA/Al").mkdir(parents=True)
    shutil.copy2(roots.path("music") / rel, dest / rel)
    before = (dest / rel).read_bytes()
    t = (roots.path("music") / rel).stat().st_mtime + 60
    os.utime(roots.path("music") / rel, (t, t))   # a later tag save that kept the size
    p = _preview(client, file_ids=[ids[rel]])
    assert p["older"] == 1 and p["skipped"] == 0 and p["bytes_to_copy"] == 0
    assert (dest / rel).read_bytes() == before


def test_anything_else_at_the_target_is_a_conflict(client, audio_samples, roots, dest):
    ids = _two_tracks(client, audio_samples, roots)
    (dest / "AA/Al").mkdir(parents=True)
    (dest / "AA/Al/01 - Song.mp3").write_bytes(b"someone else")   # newer and different
    (dest / "AA/Al/02 - Two.mp3").mkdir()                          # a folder in the way
    assert _preview(client, file_ids=list(ids.values()))["conflicts"] == 2


# ---- the streamed copy ----

def _copy(client, lines, ids):
    return lines(client.post("/library/copy", json={"selection": {"file_ids": ids}, **DEST}))


def _items(out):
    return [r for r in out if r["type"] == "item"]


def test_copy_puts_tracks_in_library_layout_under_the_chosen_folder(client, audio_samples, roots, dest, lines):
    ids = _two_tracks(client, audio_samples, roots)
    out = _copy(client, lines, list(ids.values()))
    assert out[-1]["done"] == 2 and out[-1]["failed"] == 0, out
    for rel in ids:
        assert (dest / rel).read_bytes() == (roots.path("music") / rel).read_bytes()
    assert (roots.path("music") / "AA/Al/01 - Song.mp3").exists()   # the library is only read


def test_recopy_skips_and_never_rewrites(client, audio_samples, roots, dest, lines):
    ids = _two_tracks(client, audio_samples, roots)
    rel = "AA/Al/01 - Song.mp3"
    _copy(client, lines, [ids[rel]])
    before = (dest / rel).stat().st_mtime_ns
    out = _copy(client, lines, [ids[rel]])
    assert [r["message"] for r in _items(out)] == ["Already there"]
    assert (dest / rel).stat().st_mtime_ns == before


def test_older_version_is_reported_and_left_alone(client, audio_samples, roots, dest, lines):
    ids = _two_tracks(client, audio_samples, roots)
    rel = "AA/Al/01 - Song.mp3"
    _copy(client, lines, [ids[rel]])
    old = (dest / rel).read_bytes()
    t = (roots.path("music") / rel).stat().st_mtime + 60
    os.utime(roots.path("music") / rel, (t, t))
    row = _items(_copy(client, lines, [ids[rel]]))[0]
    assert row["ok"] and row["message"] == "Older version on the drive; not replaced"
    assert (dest / rel).read_bytes() == old


def test_conflict_is_a_row_error_and_nothing_is_overwritten(client, audio_samples, roots, dest, lines):
    ids = _two_tracks(client, audio_samples, roots)
    rel = "AA/Al/01 - Song.mp3"
    (dest / "AA/Al").mkdir(parents=True)
    (dest / rel).write_bytes(b"someone else")
    out = _copy(client, lines, list(ids.values()))
    row = next(r for r in _items(out) if r["path"] == rel)
    assert not row["ok"] and row["error"]["kind"] == "target_exists"
    assert (dest / rel).read_bytes() == b"someone else" and out[-1]["done"] == 1


def test_not_enough_space_refuses_before_writing(client, audio_samples, roots, dest, monkeypatch):
    ids = _two_tracks(client, audio_samples, roots)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(100, 90, 10))
    r = client.post("/library/copy", json={"selection": {"file_ids": list(ids.values())}, **DEST})
    err = r.json()["error"]
    assert r.status_code == 507 and err["kind"] == "insufficient_space"
    assert err["detail"]["needed"] > 10 and err["detail"]["free"] == 10
    assert not list(dest.rglob("*.mp3"))


def test_sidecars_travel_and_are_never_overwritten(client, audio_samples, roots, dest, lines):
    ids = _two_tracks(client, audio_samples, roots)
    (roots.path("music") / "AA/Al/01 - Song.lrc").write_text("la la")
    (roots.path("music") / "AA/Al/02 - Two.lrc").write_text("two")
    (dest / "AA/Al").mkdir(parents=True)
    (dest / "AA/Al/01 - Song.lrc").write_text("mine")
    out = _copy(client, lines, list(ids.values()))
    assert out[-1]["failed"] == 0, out
    assert (dest / "AA/Al/01 - Song.mp3").exists() and (dest / "AA/Al/01 - Song.lrc").read_text() == "mine"
    assert (dest / "AA/Al/02 - Two.lrc").read_text() == "two"


def test_drive_removed_mid_batch_fails_the_rest_fast(client, audio_samples, roots, dest, lines, monkeypatch):
    from musicman_business import copyout
    ids = _two_tracks(client, audio_samples, roots)
    calls = {"n": 0}

    def flaky(folder, media_root):
        calls["n"] += 1
        return calls["n"] <= 2   # planning and the first track see the drive; then it's gone
    monkeypatch.setattr(copyout, "on_a_drive", flaky)
    out = _items(_copy(client, lines, list(ids.values())))
    assert out[0]["ok"] and out[1]["error"]["kind"] == "destination_gone"


def test_activity_has_one_entry_per_copied_track_and_a_summary(client, audio_samples, roots, dest, lines):
    ids = _two_tracks(client, audio_samples, roots)
    _copy(client, lines, list(ids.values()))
    acts = client.get("/activity", params={"action": "copy"}).json()["items"]
    per_track = [a for a in acts if a["src"]]
    assert sorted(a["dst"] for a in per_track) == ["media/K/MUSIC/AA/Al/01 - Song.mp3",
                                                   "media/K/MUSIC/AA/Al/02 - Two.mp3"]
    assert any("2 copied, 0 skipped, 0 older, 0 failed" in (a["dst"] or "") for a in acts if not a["src"])


# ---- final review fixes ----

def test_missing_sidecar_is_added_next_to_a_track_already_there(client, audio_samples, roots, dest, lines):
    ids = _two_tracks(client, audio_samples, roots)
    rel = "AA/Al/01 - Song.mp3"
    _copy(client, lines, [ids[rel]])
    (roots.path("music") / "AA/Al/01 - Song.lrc").write_text("la la")    # lyrics added later
    row = _items(_copy(client, lines, [ids[rel]]))[0]
    assert row["ok"] and row["message"].startswith("Already there")
    assert (dest / "AA/Al/01 - Song.lrc").read_text() == "la la"


def test_sidecar_failure_is_reported_apart_from_the_track(client, audio_samples, roots, dest, lines, monkeypatch):
    from musicman_business import fileops
    ids = _two_tracks(client, audio_samples, roots)
    rel = "AA/Al/01 - Song.mp3"
    (roots.path("music") / "AA/Al/01 - Song.lrc").write_text("la la")
    real = fileops._copy_verified

    def no_lyrics(src, dst):
        if src.suffix == ".lrc":
            raise fileops.AppError("move_failed", "Couldn't copy 01 - Song.lrc: No space left on device", 500)
        real(src, dst)
    monkeypatch.setattr(fileops, "_copy_verified", no_lyrics)
    row = _items(_copy(client, lines, [ids[rel]]))[0]
    assert not row["ok"] and row["path"] == rel
    assert "copied" in row["message"].lower() and "01 - Song.lrc" in row["message"]
    assert (dest / rel).exists()
    acts = client.get("/activity", params={"action": "copy"}).json()["items"]
    assert any(a["outcome"] == "ok" and a["dst"] == f"media/K/MUSIC/{rel}" for a in acts)


def test_data_service_errors_during_selection_are_not_swallowed(client, audio_samples, roots, dest, monkeypatch):
    from musicman_business.dataclient import DataClient
    from musicman_common.errors import AppError
    ids = _two_tracks(client, audio_samples, roots)

    async def down(self, fid):
        raise AppError("service_unavailable", "The data service isn't answering", 503)
    monkeypatch.setattr(DataClient, "get_file", down)
    r = client.post("/library/copy/preview", json={"selection": {"file_ids": list(ids.values())}, **DEST})
    assert r.status_code == 503


def test_library_file_missing_on_disk_is_counted_and_fails_its_row(client, audio_samples, roots, dest, lines):
    ids = _two_tracks(client, audio_samples, roots)
    (roots.path("music") / "AA/Al/02 - Two.mp3").unlink()
    p = _preview(client, file_ids=list(ids.values()))
    assert p["tracks"] == 2 and p["missing"] == 1
    out = _copy(client, lines, list(ids.values()))
    row = next(r for r in _items(out) if r["path"] == "AA/Al/02 - Two.mp3")
    assert not row["ok"] and row["error"]["kind"] == "file_missing"
    assert out[-1]["failed"] == 1


def test_drive_io_error_mid_batch_is_destination_gone_with_a_path(client, audio_samples, roots, dest, lines,
                                                                   monkeypatch):
    import errno

    from musicman_business import copyout
    ids = _two_tracks(client, audio_samples, roots)
    calls = {"n": 0}

    def failing(folder, media_root):
        calls["n"] += 1
        if calls["n"] > 2:
            raise OSError(errno.EIO, "Input/output error")
        return True
    monkeypatch.setattr(copyout, "on_a_drive", failing)
    row = _items(_copy(client, lines, list(ids.values())))[1]
    assert row["error"]["kind"] == "destination_gone" and row["path"] == "AA/Al/02 - Two.mp3"


def test_io_error_while_cleaning_up_keeps_the_copy_error(client, audio_samples, roots, dest, lines, monkeypatch):
    import errno
    import pathlib

    from musicman_business import fileops
    ids = _two_tracks(client, audio_samples, roots)
    rel = "AA/Al/01 - Song.mp3"

    def eio(*a, **k):
        raise OSError(errno.EIO, "Input/output error")
    real_exists = pathlib.Path.exists

    def exists(self, *a, **k):
        if self.name.startswith(".") and "MUSIC" in self.parts:   # the hidden temp file on the drive
            raise OSError(errno.EIO, "Input/output error")
        return real_exists(self, *a, **k)
    monkeypatch.setattr(fileops.shutil, "copyfileobj", eio)
    monkeypatch.setattr(pathlib.Path, "exists", exists)
    row = _items(_copy(client, lines, [ids[rel]]))[0]
    assert row["error"]["kind"] == "move_failed" and row["path"] == rel
    acts = client.get("/activity", params={"action": "copy"}).json()["items"]
    assert any(a["outcome"] == "failed" and a["src"] == f"music/{rel}" for a in acts)


def test_summary_line_separates_copied_skipped_and_lists_older(client, audio_samples, roots, dest, lines):
    ids = _two_tracks(client, audio_samples, roots)
    a, b = "AA/Al/01 - Song.mp3", "AA/Al/02 - Two.mp3"
    _copy(client, lines, [ids[a], ids[b]])
    t = (roots.path("music") / b).stat().st_mtime + 60
    os.utime(roots.path("music") / b, (t, t))
    s = _copy(client, lines, [ids[a], ids[b]])[-1]
    assert s["copied"] == 0 and s["skipped"] == 1 and s["older"] == [b]


# ---- minor fixes ----

def test_blank_folder_name_is_refused(client, roots, on_drive):
    (roots.path("media") / "K").mkdir()
    r = client.post("/fs/mkdir", json={"root": "media", "path": "K", "name": "   "})
    assert r.status_code == 422 and list((roots.path("media") / "K").iterdir()) == []


def test_mkdir_failure_is_a_clear_error(client, roots, on_drive, monkeypatch):
    import pathlib
    (roots.path("media") / "K").mkdir()

    def refuse(self, *a, **k):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(pathlib.Path, "mkdir", refuse)
    r = client.post("/fs/mkdir", json={"root": "media", "path": "K", "name": "MUSIC"})
    assert r.status_code == 403 and "Permission denied" in r.json()["error"]["message"]


def test_space_check_counts_sidecars_and_speaks_in_megabytes(client, audio_samples, roots, dest, monkeypatch):
    ids = _two_tracks(client, audio_samples, roots)
    (roots.path("music") / "AA/Al/01 - Song.lrc").write_bytes(b"x" * 50_000)
    tracks = sum((roots.path("music") / r).stat().st_size for r in ids)
    assert _preview(client, file_ids=list(ids.values()))["bytes_to_copy"] == tracks + 50_000
    monkeypatch.setattr(shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10**9, 0, tracks))
    r = client.post("/library/copy", json={"selection": {"file_ids": list(ids.values())}, **DEST})
    err = r.json()["error"]
    assert r.status_code == 507 and " MB needed" in err["message"] and str(tracks) not in err["message"]


def test_folders_are_made_only_below_the_chosen_folder(tmp_path):
    from musicman_business import copyout
    from musicman_common.errors import AppError
    chosen = tmp_path / "K" / "MUSIC"                  # the drive went away: its folder is gone
    with pytest.raises(AppError) as e:
        copyout.make_dirs(chosen, chosen / "AA" / "Al", dev=None)
    assert e.value.kind == "destination_gone" and not chosen.exists()
    chosen.mkdir(parents=True)
    copyout.make_dirs(chosen, chosen / "AA" / "Al", dev=chosen.stat().st_dev)
    assert (chosen / "AA" / "Al").is_dir()
    with pytest.raises(AppError) as e:
        copyout.make_dirs(chosen, chosen / "BB", dev=chosen.stat().st_dev + 1)   # now on another filesystem
    assert e.value.kind == "destination_gone"


def test_a_track_outside_the_library_fails_only_its_row(client, audio_samples, roots, dest, lines, tmp_path):
    ids = _two_tracks(client, audio_samples, roots)
    outside = tmp_path / "elsewhere.mp3"
    link = roots.path("music") / "AA/Al/02 - Two.mp3"
    outside.write_bytes(link.read_bytes())
    link.unlink()
    link.symlink_to(outside)
    p = _preview(client, file_ids=list(ids.values()))
    assert p["tracks"] == 2 and p["refused"] == 1
    out = _copy(client, lines, list(ids.values()))
    row = next(r for r in _items(out) if r["path"] == "AA/Al/02 - Two.mp3")
    assert not row["ok"] and row["error"]["kind"] == "path_outside_roots"
    assert (dest / "AA/Al/01 - Song.mp3").exists() and not (dest / "AA/Al/02 - Two.mp3").exists()
