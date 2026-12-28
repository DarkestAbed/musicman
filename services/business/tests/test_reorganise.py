from musicman_business.tags.io import write_tags
from musicman_business.tags.model import TagFields

GOOD = {"title": "Song", "artist": "A", "album_artist": "AA", "album": "Al", "track_no": 1}


def _lib(client, audio_samples, roots, rel, **tags):
    p = audio_samples("x.mp3", dest_dir=roots.path("music"), as_name=rel)
    write_tags(p, TagFields(**(GOOD | tags)))
    return p


def _setup(client, audio_samples, roots):
    _lib(client, audio_samples, roots, "AA/Al/01 - Song.mp3")                      # already right
    _lib(client, audio_samples, roots, "misc/track2.mp3", track_no=2, title="Two")  # needs moving
    _lib(client, audio_samples, roots, "misc/notags.mp3", album=None)               # unplaceable
    _lib(client, audio_samples, roots, "misc/dupe.mp3")                             # collides with 01
    client.post("/scan/music")


def test_preview_lists_only_changes(client, audio_samples, roots):
    _setup(client, audio_samples, roots)
    p = client.post("/library/reorganise/preview", json={}).json()
    assert [(m["from"], m["to"]) for m in p["moves"]] == [("misc/track2.mp3", "AA/Al/02 - Two.mp3")]


def test_preview_reports_unplaceable_and_collisions(client, audio_samples, roots):
    _setup(client, audio_samples, roots)
    p = client.post("/library/reorganise/preview", json={}).json()
    assert [(u["path"], u["missing"]) for u in p["unplaceable"]] == [("misc/notags.mp3", ["album"])]
    assert [(c["path"], c["to"]) for c in p["collisions"]] == [("misc/dupe.mp3", "AA/Al/01 - Song.mp3")]


def test_preview_scoped_to_album_artist(client, audio_samples, roots):
    _setup(client, audio_samples, roots)
    _lib(client, audio_samples, roots, "zz/x.mp3", album_artist="Other", title="X")
    client.post("/scan/music")
    p = client.post("/library/reorganise/preview", json={"album_artist": "Other"}).json()
    assert [m["to"] for m in p["moves"]] == ["Other/Al/01 - X.mp3"]


def test_reorganise_executes_and_prunes(client, audio_samples, roots, lines):
    _setup(client, audio_samples, roots)
    out = lines(client.post("/library/reorganise", json={}))
    assert out[-1]["done"] == 1 and out[-1]["failed"] == 1  # the collision row
    assert (roots.path("music") / "AA" / "Al" / "02 - Two.mp3").is_file()
    assert not (roots.path("music") / "misc" / "track2.mp3").exists()
    assert (roots.path("music") / "misc" / "notags.mp3").exists()
    assert len(client.get("/duplicates").json()) == 1


def _titles_at(roots, *rels):
    from musicman_business.tags.io import read_tags
    return [read_tags(roots.path("music") / r).title for r in rels]


def test_swapped_paths_are_moves_not_collisions(client, audio_samples, roots, lines):
    # each file sits where the other belongs: A→B while B→A
    _lib(client, audio_samples, roots, "AA/Al/01 - One.mp3", track_no=2, title="Two")
    _lib(client, audio_samples, roots, "AA/Al/02 - Two.mp3", track_no=1, title="One")
    client.post("/scan/music")
    p = client.post("/library/reorganise/preview", json={}).json()
    assert p["collisions"] == [] and len(p["moves"]) == 2
    out = lines(client.post("/library/reorganise", json={}))
    assert out[-1]["done"] == 2 and out[-1]["failed"] == 0, out
    assert _titles_at(roots, "AA/Al/01 - One.mp3", "AA/Al/02 - Two.mp3") == ["One", "Two"]
    assert client.get("/duplicates").json() == []
    paths = sorted(f["rel_path"] for f in client.get("/files", params={"root": "music"}).json()["items"])
    assert paths == ["AA/Al/01 - One.mp3", "AA/Al/02 - Two.mp3"]


def test_a_chain_of_moves_runs_in_an_order_that_works(client, audio_samples, roots, lines):
    # 01 must move to 03 before 02 can take 01's place
    _lib(client, audio_samples, roots, "AA/Al/01 - One.mp3", track_no=3, title="Three")
    _lib(client, audio_samples, roots, "AA/Al/02 - Two.mp3", track_no=1, title="One")
    client.post("/scan/music")
    out = lines(client.post("/library/reorganise", json={}))
    assert out[-1]["done"] == 2 and out[-1]["failed"] == 0, out
    assert _titles_at(roots, "AA/Al/01 - One.mp3", "AA/Al/03 - Three.mp3") == ["One", "Three"]
