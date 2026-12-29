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


# ---- planning cost (final review): each target is checked on disk once; ordering is not quadratic ----

def _fake(n):
    by_id = {i: {"id": i, "rel_path": f"old/{i:05d}.mp3"} for i in range(n)}
    return by_id, {i: f"new/{i:05d}.mp3" for i in range(n)}


def test_settle_checks_each_target_once_even_with_collisions():
    from musicman_business import reorganise
    by_id, wanted = _fake(2000)
    for i in range(0, 2000, 7):
        wanted[i] = "new/taken.mp3" if i % 2 else wanted[i]     # many movers claim one target
    seen = []

    def exists(rel):
        seen.append(rel)
        return rel.startswith("new/0")                           # some targets already hold other files
    wanted, collisions = reorganise.settle(by_id, wanted, exists)
    assert len(seen) <= len(set(seen)) and collisions


def test_settle_matches_the_rules_on_a_cascade():
    from musicman_business import reorganise
    by_id = {1: {"id": 1, "rel_path": "a"}, 2: {"id": 2, "rel_path": "b"}, 3: {"id": 3, "rel_path": "c"}}
    # 1 wants b (b is leaving, fine); 2 wants x, which another file holds → 2 stays, so 1 now clashes too
    wanted, collisions = reorganise.settle(by_id, {1: "b", 2: "x", 3: "d"}, lambda rel: rel in {"a", "b", "c", "x"})
    assert wanted == {3: "d"}
    assert {(c["file_id"], c["with_file_id"]) for c in collisions} == {(2, None), (1, 2)}


def test_ordering_a_long_chain_is_fast():
    import time

    from musicman_business import reorganise
    n = 20000
    by_id = {i: {"id": i, "rel_path": f"p{i:05d}"} for i in range(n)}
    wanted = {i: f"p{i + 1:05d}" for i in range(n)}             # each move needs the next one done first
    start = time.perf_counter()
    order = reorganise._ordered(by_id, wanted)
    assert time.perf_counter() - start < 2
    assert [m["file_id"] for m in order] == list(range(n - 1, -1, -1))


def _swap(client, audio_samples, roots):
    _lib(client, audio_samples, roots, "AA/Al/01 - One.mp3", track_no=2, title="Two")
    _lib(client, audio_samples, roots, "AA/Al/02 - Two.mp3", track_no=1, title="One")
    client.post("/scan/music")


def test_a_missing_file_in_a_cycle_fails_only_its_own_rows(client, audio_samples, roots, lines):
    _swap(client, audio_samples, roots)
    (roots.path("music") / "AA/Al/01 - One.mp3").unlink()       # the file to park: gone from disk, still listed
    r = client.post("/library/reorganise", json={})
    assert r.status_code == 200, r.text
    out = lines(r)
    assert out[-1]["done"] >= 1, out
    assert _titles_at(roots, "AA/Al/01 - One.mp3") == ["One"]   # the other file still reached its place


def test_parking_a_file_is_in_activity(client, audio_samples, roots, lines):
    _swap(client, audio_samples, roots)
    lines(client.post("/library/reorganise", json={}))
    acts = client.get("/activity", params={"action": "reorganise"}).json()["items"]
    assert any((a["dst"] or "").endswith(" (moving).mp3") and a["outcome"] == "ok" for a in acts), acts
