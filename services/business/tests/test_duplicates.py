from musicman_business.tags.io import read_cover, read_tags, write_tags
from musicman_business.tags.model import TagFields

GOOD = {"title": "Song", "artist": "A", "album_artist": "AA", "album": "Al", "track_no": 1}
PNG = bytes.fromhex("89504e470d0a1a0a") + b"rest"


def _put(audio_samples, roots, root, rel, name, cover=None, **tags):
    p = audio_samples(name, dest_dir=roots.path(root), as_name=rel)
    write_tags(p, TagFields(**(GOOD | tags)), cover=cover)
    return p


def test_detect_then_list(client, audio_samples, roots, lines):
    _put(audio_samples, roots, "incoming", "a.mp3", "x_128.mp3")
    _put(audio_samples, roots, "incoming", "b.flac", "x.flac")
    client.post("/scan/incoming")
    out = lines(client.post("/duplicates/detect"))
    assert out[-1]["done"] == 1
    groups = client.get("/duplicates").json()
    assert len(groups) == 1
    members = {m["file"]["rel_path"]: m for m in groups[0]["members"]}
    assert members["b.flac"]["suggested_winner"] and members["b.flac"]["reason"] == "FLAC beats MP3 128 kbps"
    assert members["a.mp3"]["label"] == "MP3 128 kbps" and members["a.mp3"]["exact_copy"] is False
    assert client.get("/files", params={"status": "duplicate"}).json()["total"] == 2


def test_detect_twice_does_not_duplicate_groups(client, audio_samples, roots, lines):
    _put(audio_samples, roots, "incoming", "a.mp3", "x_128.mp3")
    _put(audio_samples, roots, "incoming", "b.mp3", "x.mp3")
    client.post("/scan/incoming")
    lines(client.post("/duplicates/detect"))
    lines(client.post("/duplicates/detect"))
    assert len(client.get("/duplicates").json()) == 1


def test_exact_copy_flag(client, audio_samples, roots, lines):
    p = _put(audio_samples, roots, "incoming", "a.mp3", "x.mp3")
    (roots.path("incoming") / "copy").mkdir()
    (roots.path("incoming") / "copy" / "a.mp3").write_bytes(p.read_bytes())
    client.post("/scan/incoming")
    lines(client.post("/duplicates/detect"))
    members = client.get("/duplicates").json()[0]["members"]
    assert all(m["exact_copy"] for m in members)


def test_resolve_merges_and_removes_loser(client, audio_samples, roots, lines):
    lo = _put(audio_samples, roots, "incoming", "a.mp3", "x_128.mp3", cover=PNG, genre="Rock")
    hi = _put(audio_samples, roots, "incoming", "b.mp3", "x.mp3")
    client.post("/scan/incoming")
    lines(client.post("/duplicates/detect"))
    g = client.get("/duplicates").json()[0]
    winner = next(m["file_id"] for m in g["members"] if m["suggested_winner"])
    assert client.get(f"/files/{winner}").json()["rel_path"] == "b.mp3"
    r = client.post(f"/duplicates/{g['id']}/resolve", json={"winner_id": winner, "apply_merge": True})
    assert r.status_code == 200, r.text
    assert read_tags(hi).genre == "Rock" and read_cover(hi) == PNG
    assert not lo.exists() and (roots.path("removed") / "incoming" / "a.mp3").exists()
    assert client.get("/duplicates").json() == []
    assert client.get(f"/files/{winner}").json()["status"] == "ready"   # an incoming status, not "new"


def test_resolve_upgrade_replaces_library_file(client, audio_samples, roots, lines):
    lib = _put(audio_samples, roots, "music", "AA/Al/01 - Song.mp3", "x.mp3", genre="Jazz")
    flac = _put(audio_samples, roots, "incoming", "new.flac", "x.flac")
    client.post("/scan/music")
    client.post("/scan/incoming")
    lines(client.post("/duplicates/detect"))
    g = client.get("/duplicates").json()[0]
    winner = next(m["file_id"] for m in g["members"] if m["suggested_winner"])
    r = client.post(f"/duplicates/{g['id']}/resolve", json={"winner_id": winner, "apply_merge": True})
    assert r.status_code == 200, r.text
    new = roots.path("music") / "AA" / "Al" / "01 - Song.flac"
    assert new.is_file() and not flac.exists() and not lib.exists()
    assert (roots.path("removed") / "music" / "AA" / "Al" / "01 - Song.mp3").is_file()
    assert read_tags(new).genre == "Jazz"
    rec = client.get(f"/files/{winner}").json()
    assert rec["root"] == "music" and rec["status"] == "library"


def test_resolve_with_non_member_rejected(client, audio_samples, roots, lines):
    _put(audio_samples, roots, "incoming", "a.mp3", "x_128.mp3")
    _put(audio_samples, roots, "incoming", "b.mp3", "x.mp3")
    client.post("/scan/incoming")
    lines(client.post("/duplicates/detect"))
    g = client.get("/duplicates").json()[0]
    r = client.post(f"/duplicates/{g['id']}/resolve", json={"winner_id": 999, "apply_merge": False})
    assert r.status_code == 400 and r.json()["error"]["kind"] == "not_a_member"


def _group(client, lines):
    lines(client.post("/duplicates/detect"))
    g = client.get("/duplicates").json()[0]
    winner = next(m["file_id"] for m in g["members"] if m["suggested_winner"])
    loser = next(m["file_id"] for m in g["members"] if not m["suggested_winner"])
    return g, winner, loser


def test_resolve_skips_a_loser_already_removed(client, audio_samples, roots, lines):
    _put(audio_samples, roots, "incoming", "a.mp3", "x_128.mp3")
    _put(audio_samples, roots, "incoming", "b.mp3", "x.mp3")
    client.post("/scan/incoming")
    g, winner, loser = _group(client, lines)
    lines(client.post("/files/remove", json={"file_ids": [loser]}))
    r = client.post(f"/duplicates/{g['id']}/resolve", json={"winner_id": winner, "apply_merge": True})
    assert r.status_code == 200, r.text
    assert client.get("/duplicates").json() == []


def test_resolve_skips_a_loser_missing_on_disk(client, audio_samples, roots, lines):
    lo = _put(audio_samples, roots, "incoming", "a.mp3", "x_128.mp3")
    _put(audio_samples, roots, "incoming", "b.mp3", "x.mp3")
    client.post("/scan/incoming")
    g, winner, _ = _group(client, lines)
    lo.unlink()
    r = client.post(f"/duplicates/{g['id']}/resolve", json={"winner_id": winner, "apply_merge": False})
    assert r.status_code == 200, r.text
    assert client.get("/duplicates").json() == []


def test_resolve_checks_the_winner_fits_the_library_before_removing_anything(client, audio_samples, roots, lines):
    rid = "11111111-1111-1111-1111-111111111111"
    lib = _put(audio_samples, roots, "music", "AA/Al/01 - Song.mp3", "x_128.mp3", mb_recording_id=rid)
    _put(audio_samples, roots, "incoming", "new.flac", "x.flac", album=None, mb_recording_id=rid)
    client.post("/scan/music")
    client.post("/scan/incoming")
    g, winner, _ = _group(client, lines)
    assert client.get(f"/files/{winner}").json()["root"] == "incoming"
    r = client.post(f"/duplicates/{g['id']}/resolve", json={"winner_id": winner, "apply_merge": False})
    assert r.status_code == 422 and r.json()["error"]["kind"] == "missing_tags"
    assert lib.is_file()


def test_find_duplicates_does_not_compare_every_pair(monkeypatch):
    from musicman_business import duplicates
    calls = 0
    real = duplicates.same_track

    def counting(a, b):
        nonlocal calls
        calls += 1
        return real(a, b)
    monkeypatch.setattr(duplicates, "same_track", counting)

    def rec(i, root):
        return {"id": i, "root": root, "status": "new", "info": {"duration": 200},
                "tags": {"title": f"Song {i}", "artist": "A", "album": "Al"}}
    incoming = [rec(i, "incoming") for i in range(300)]
    library = [rec(i, "music") for i in range(1000, 4000)]
    assert duplicates.find_duplicates(incoming, [*incoming, *library]) == []
    assert calls < 3000


def test_groups_show_what_each_member_would_gain_from_a_merge(client, audio_samples, roots, lines):
    _put(audio_samples, roots, "incoming", "a.mp3", "x_128.mp3", cover=PNG, genre="Rock")
    _put(audio_samples, roots, "incoming", "b.mp3", "x.mp3")
    client.post("/scan/incoming")
    lines(client.post("/duplicates/detect"))
    members = {m["file"]["rel_path"]: m for m in client.get("/duplicates").json()[0]["members"]}
    assert members["b.mp3"]["merge_preview"] == ["genre", "cover"]
    assert members["a.mp3"]["merge_preview"] == []
