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
