import asyncio

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from musicman_business.enrich.matching import group_by_album, map_tracks
from musicman_business.enrich.ratelimit import RateLimiter
from musicman_business.tags.io import read_cover, read_tags, write_tags
from musicman_business.tags.model import TagFields

MB = "https://musicbrainz.org/ws/2"
PNG = bytes.fromhex("89504e470d0a1a0a") + b"cover"


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    async def sleep(self, s):
        self.t += s


async def test_rate_limiter_spacing():
    c = FakeClock()
    lim = RateLimiter(1.0, clock=c.now, sleep=c.sleep)
    for _ in range(5):
        await lim.acquire()
    assert c.t >= 4.0


async def test_limiter_shared_across_concurrent_batches():
    lim = RateLimiter(20.0)
    loop = asyncio.get_running_loop()
    start = loop.time()

    async def batch():
        for _ in range(3):
            await lim.acquire()
    await asyncio.gather(batch(), batch())
    assert loop.time() - start >= 0.24  # 6 calls at 20/s: 5 gaps of 0.05 s


def _release(n=3, rid="rel-1"):
    return {"id": rid, "title": "Al", "date": "2001-05-01", "country": "GB",
            "artist-credit": [{"name": "AA", "joinphrase": "", "artist": {"id": "aa-id", "name": "AA"}}],
            "release-group": {"id": "rg-1"},
            "media": [{"position": 1, "track-count": n, "tracks": [
                {"position": i, "number": str(i), "title": f"Real {i}", "length": 2000,
                 "recording": {"id": f"rec-{i}", "title": f"Real {i}", "length": 2000,
                               "artist-credit": [{"name": "A", "joinphrase": "", "artist": {"id": "a-id"}}]}}
                for i in range(1, n + 1)]}]}


def test_track_mapping_by_position_and_duration():
    from musicman_business.enrich.musicbrainz import parse_release
    rel = parse_release(_release(3))
    recs = [{"id": 10, "tags": {"track_no": 2, "title": "x"}, "info": {"duration": 2.1}},
            {"id": 11, "tags": {"title": "Real 3"}, "info": {"duration": 2.0}},
            {"id": 12, "tags": {"track_no": 1}, "info": {"duration": 99.0}}]
    m = map_tracks(recs, rel)
    assert m[10].recording_id == "rec-2" and m[11].recording_id == "rec-3" and m[12] is None


def test_group_by_album():
    recs = [{"id": 1, "rel_path": "a/1.mp3", "tags": {"album": "Al", "artist": "A"}},
            {"id": 2, "rel_path": "b/2.mp3", "tags": {"album": "al", "artist": "a"}},
            {"id": 3, "rel_path": "c/3.mp3", "tags": {"album": "Other", "artist": "A"}},
            {"id": 4, "rel_path": "d/x.mp3", "tags": {}}, {"id": 5, "rel_path": "d/y.mp3", "tags": {}}]
    assert sorted(sorted(r["id"] for r in g) for g in group_by_album(recs)) == [[1, 2], [3], [4, 5]]


@pytest.fixture
def eclient(settings, data):
    from musicman_business.enrich.service import Enricher
    from musicman_business.main import build_app
    settings.acoustid_key = "key"
    enr = Enricher(settings, mb_limit=RateLimiter(1000), acoustid_limit=RateLimiter(1000))
    with TestClient(build_app(settings=settings, data=data, enricher=enr), raise_server_exceptions=False) as c:
        yield c


def _scan_files(client, audio_samples, roots, specs):
    for rel, tags in specs:
        p = audio_samples("x.mp3", dest_dir=roots.path("incoming"), as_name=rel)
        write_tags(p, TagFields(**tags))
    client.post("/scan/incoming")
    items = client.get("/files", params={"root": "incoming"}).json()["items"]
    return {f["rel_path"]: f["id"] for f in items}


@respx.mock
def test_album_batch_one_release_search(eclient, audio_samples, roots, lines):
    ids = _scan_files(eclient, audio_samples, roots, [
        (f"Al/{i}.mp3", {"title": f"t{i}", "artist": "A", "album": "Al", "track_no": i}) for i in (1, 2, 3)])
    search = respx.get(f"{MB}/release").mock(return_value=httpx.Response(200, json={"releases": [
        {"id": "rel-1", "score": 100, "title": "Al", "date": "2001", "country": "GB", "track-count": 3,
         "artist-credit": [{"name": "AA", "joinphrase": ""}]}]}))
    get = respx.get(f"{MB}/release/rel-1").mock(return_value=httpx.Response(200, json=_release(3)))
    out = lines(eclient.post("/enrich", json={"file_ids": list(ids.values())}))
    assert out[-1]["done"] == 3, out
    assert search.call_count == 1 and get.call_count == 1
    assert "musicman" in search.calls[0].request.headers["User-Agent"]
    for i in (1, 2, 3):
        s = eclient.get(f"/files/{ids[f'Al/{i}.mp3']}/edit").json()["suggestions"]
        mb = next(x for x in s if x["source"] == "musicbrainz")
        f = mb["fields"]
        assert f["title"] == f"Real {i}" and f["mb_release_id"] == "rel-1" and f["album_artist"] == "AA"
        assert f["track_total"] == 3 and f["date"] == "2001-05-01" and f["mb_release_group_id"] == "rg-1"
        assert f["cover_url"] == "https://coverartarchive.org/release/rel-1/front-500"
        assert mb["candidates"][0]["id"] == "rel-1"


@respx.mock
def test_single_recording_search(eclient, audio_samples, roots, lines):
    ids = _scan_files(eclient, audio_samples, roots, [("s.mp3", {"title": "Song", "artist": "A"})])
    respx.get(f"{MB}/recording").mock(return_value=httpx.Response(200, json={"recordings": [
        {"id": "rec-9", "score": 95, "title": "Song", "length": 2000,
         "artist-credit": [{"name": "A", "joinphrase": "", "artist": {"id": "a-id"}}],
         "releases": [{"id": "rel-9", "title": "Album", "date": "1999", "release-group": {"id": "rg-9"},
                       "media": [{"position": 1, "track-count": 10, "track": [{"number": "4"}]}]}]}]}))
    out = lines(eclient.post("/enrich", json={"file_ids": list(ids.values())}))
    assert out[-1]["done"] == 1, out
    s = next(x for x in eclient.get(f"/files/{ids['s.mp3']}/edit").json()["suggestions"]
             if x["source"] == "musicbrainz")
    assert s["fields"]["mb_recording_id"] == "rec-9" and s["fields"]["track_no"] == 4
    assert s["fields"]["album"] == "Album" and s["fields"]["track_total"] == 10


@respx.mock
def test_single_falls_back_to_acoustid_when_untagged(eclient, audio_samples, roots, lines, monkeypatch):
    import musicman_business.enrich.acoustid as ac
    monkeypatch.setattr(ac, "fingerprint", lambda path: (2.0, "FPRINT"))
    ids = _scan_files(eclient, audio_samples, roots, [("u.mp3", {})])
    lookup = respx.post("https://api.acoustid.org/v2/lookup").mock(return_value=httpx.Response(200, json={
        "status": "ok", "results": [{"id": "acid-1", "score": 0.97, "recordings": [{"id": "rec-5"}]}]}))
    respx.get(f"{MB}/recording/rec-5").mock(return_value=httpx.Response(200, json={
        "id": "rec-5", "title": "Found", "length": 2000,
        "artist-credit": [{"name": "Z", "joinphrase": "", "artist": {"id": "z-id"}}],
        "releases": [{"id": "rel-5", "title": "ZZ", "date": "2010", "release-group": {"id": "rg-5"},
                      "media": [{"position": 1, "track-count": 8, "tracks": [{"number": "2", "position": 2}]}]}]}))
    out = lines(eclient.post("/enrich", json={"file_ids": list(ids.values())}))
    assert out[-1]["done"] == 1, out
    assert lookup.calls[0].request.content.decode().count("FPRINT") == 1
    s = eclient.get(f"/files/{ids['u.mp3']}/edit").json()["suggestions"]
    a = next(x for x in s if x["source"] == "acoustid")
    assert a["fields"]["title"] == "Found" and a["fields"]["mb_recording_id"] == "rec-5"
    assert eclient.get(f"/files/{ids['u.mp3']}").json()["acoustid_id"] == "acid-1"


@respx.mock
def test_mb_down_is_per_file_error_and_batch_continues(eclient, audio_samples, roots, lines):
    ids = _scan_files(eclient, audio_samples, roots, [("a.mp3", {"title": "A1", "artist": "X"}),
                                                      ("b.mp3", {"title": "B1", "artist": "Y", "album": "Q"})])
    route = respx.get(f"{MB}/recording").mock(return_value=httpx.Response(503))
    out = lines(eclient.post("/enrich", json={"file_ids": list(ids.values())}))
    assert route.call_count == 2
    assert [x["error"]["kind"] for x in out[:-1]] == ["external_api", "external_api"]
    assert out[0]["error"]["detail"]["provider"] == "musicbrainz"
    assert out[-1]["failed"] == 2


@respx.mock
def test_no_match_is_row_error(eclient, audio_samples, roots, lines):
    ids = _scan_files(eclient, audio_samples, roots, [("a.mp3", {"title": "A1", "artist": "X"})])
    respx.get(f"{MB}/recording").mock(return_value=httpx.Response(200, json={"recordings": []}))
    respx.post("https://api.acoustid.org/v2/lookup").mock(
        return_value=httpx.Response(200, json={"status": "ok", "results": []}))
    import musicman_business.enrich.acoustid as ac
    ac_fp = ac.fingerprint
    ac.fingerprint = lambda p: (2.0, "FP")
    try:
        out = lines(eclient.post("/enrich", json={"file_ids": list(ids.values())}))
    finally:
        ac.fingerprint = ac_fp
    assert out[0]["error"]["kind"] == "no_match"


def test_large_batch_warning_header(eclient):
    r = eclient.post("/enrich", json={"file_ids": list(range(1000, 1051))})
    assert r.headers.get("X-Musicman-Warning") == "large-batch"


@respx.mock
def test_no_file_written_by_enrich(eclient, audio_samples, roots, lines):
    ids = _scan_files(eclient, audio_samples, roots, [("s.mp3", {"title": "Song", "artist": "A"})])
    before = (roots.path("incoming") / "s.mp3").read_bytes()
    respx.get(f"{MB}/recording").mock(return_value=httpx.Response(200, json={"recordings": [
        {"id": "r", "score": 99, "title": "Other", "artist-credit": [{"name": "B", "joinphrase": ""}],
         "releases": []}]}))
    lines(eclient.post("/enrich", json={"file_ids": list(ids.values())}))
    assert (roots.path("incoming") / "s.mp3").read_bytes() == before


@respx.mock
def test_apply_release_switches_candidate(eclient, audio_samples, roots):
    ids = _scan_files(eclient, audio_samples, roots, [
        (f"Al/{i}.mp3", {"title": f"t{i}", "artist": "A", "album": "Al", "track_no": i}) for i in (1, 2)])
    respx.get(f"{MB}/release/rel-2").mock(return_value=httpx.Response(200, json=_release(2, "rel-2")))
    r = eclient.post("/enrich/apply-release", json={"file_ids": list(ids.values()), "release_id": "rel-2"})
    assert r.status_code == 200 and r.json()["mapped"] == 2
    s = eclient.get(f"/files/{ids['Al/1.mp3']}/edit").json()["suggestions"]
    assert next(x for x in s if x["source"] == "musicbrainz")["fields"]["mb_release_id"] == "rel-2"


@respx.mock
def test_save_with_cover_from_suggestion(eclient, audio_samples, roots, data):
    ids = _scan_files(eclient, audio_samples, roots, [("s.mp3", {"title": "Song", "artist": "A"})])
    fid = ids["s.mp3"]
    sug = asyncio.run(data.add_suggestion(fid, "musicbrainz", {"cover_url": "https://coverartarchive.org/x"}))
    respx.get("https://coverartarchive.org/x").mock(return_value=httpx.Response(200, content=PNG))
    r = eclient.put(f"/files/{fid}/tags", json={"fields": {"title": "Song", "artist": "A"},
                                                "cover_from": f"suggestion:{sug['id']}"})
    assert r.status_code == 200, r.text
    assert read_cover(roots.path("incoming") / "s.mp3") == PNG
    assert read_tags(roots.path("incoming") / "s.mp3").title == "Song"


@respx.mock
def test_album_candidates_name_every_file_of_the_album(eclient, audio_samples, roots, lines):
    ids = _scan_files(eclient, audio_samples, roots, [
        (f"Al/{i}.mp3", {"title": f"t{i}", "artist": "A", "album": "Al", "track_no": i}) for i in (1, 2, 3)])
    respx.get(f"{MB}/release").mock(return_value=httpx.Response(200, json={"releases": [
        {"id": "rel-1", "score": 100, "title": "Al", "track-count": 3, "artist-credit": [{"name": "AA"}]}]}))
    respx.get(f"{MB}/release/rel-1").mock(return_value=httpx.Response(200, json=_release(3)))
    lines(eclient.post("/enrich", json={"file_ids": list(ids.values())}))
    s = eclient.get(f"/files/{ids['Al/1.mp3']}/edit").json()["suggestions"]
    mb = next(x for x in s if x["source"] == "musicbrainz")
    assert sorted(mb["candidates"][0]["file_ids"]) == sorted(ids.values())


def _two_recordings():
    def rec(rid, title, album):
        return {"id": rid, "score": 95, "title": title, "length": 2000,
                "artist-credit": [{"name": "A", "joinphrase": "", "artist": {"id": "a-id"}}],
                "releases": [{"id": f"rel-{rid}", "title": album, "date": "1999",
                              "media": [{"position": 1, "track-count": 10, "track": [{"number": "4"}]}]}]}
    return {"recordings": [rec("rec-1", "Song", "Album"), rec("rec-2", "Song (Live)", "Live")]}


@respx.mock
def test_pick_switches_to_another_track_candidate(eclient, audio_samples, roots, lines):
    ids = _scan_files(eclient, audio_samples, roots, [("s.mp3", {"title": "Song", "artist": "A"})])
    respx.get(f"{MB}/recording").mock(return_value=httpx.Response(200, json=_two_recordings()))
    lines(eclient.post("/enrich", json={"file_ids": list(ids.values())}))
    sug = next(x for x in eclient.get(f"/files/{ids['s.mp3']}/edit").json()["suggestions"]
               if x["source"] == "musicbrainz")
    r = eclient.post("/enrich/pick", json={"suggestion_id": sug["id"], "index": 1})
    assert r.status_code == 200, r.text
    now = next(x for x in eclient.get(f"/files/{ids['s.mp3']}/edit").json()["suggestions"]
               if x["source"] == "musicbrainz")
    assert now["fields"]["mb_recording_id"] == "rec-2" and now["fields"]["album"] == "Live"
    assert [c.get("selected") for c in now["candidates"]] == [False, True]


@respx.mock
def test_accept_batch_writes_suggested_values(eclient, audio_samples, roots, lines):
    ids = _scan_files(eclient, audio_samples, roots, [("s.mp3", {"title": "Song", "artist": "A", "genre": "Pop"})])
    respx.get(f"{MB}/recording").mock(return_value=httpx.Response(200, json=_two_recordings()))
    lines(eclient.post("/enrich", json={"file_ids": list(ids.values())}))
    respx.get(url__startswith="https://coverartarchive.org/").mock(return_value=httpx.Response(404))
    out = lines(eclient.post("/files/tags/accept", json={"file_ids": list(ids.values())}))
    assert out[-1]["done"] == 1, out
    t = read_tags(roots.path("incoming") / "s.mp3")
    assert t.album == "Album" and t.mb_recording_id == "rec-1" and t.genre == "Pop"
    sugs = eclient.get(f"/files/{ids['s.mp3']}/edit").json()["suggestions"]
    assert not [s for s in sugs if s["source"] == "musicbrainz"]  # no longer pending


@respx.mock
def test_suggestions_found_online_put_a_ready_file_back_in_review(eclient, audio_samples, roots, lines):
    ids = _scan_files(eclient, audio_samples, roots, [("s.mp3", {"title": "Song", "artist": "A", "album": "B",
                                                               "track_no": 1})])
    respx.get(f"{MB}/recording").mock(return_value=httpx.Response(200, json={"recordings": [
        {"id": "rec-9", "score": 95, "title": "Song", "length": 2000,
         "artist-credit": [{"name": "A", "joinphrase": "", "artist": {"id": "a-id"}}], "releases": []}]}))
    assert eclient.get(f"/files/{ids['s.mp3']}").json()["status"] == "ready"
    assert lines(eclient.post("/enrich", json={"file_ids": [ids["s.mp3"]]}))[-1]["done"] == 1
    assert eclient.get(f"/files/{ids['s.mp3']}").json()["status"] == "needs_review"
