"""Incoming statuses (spec §14): ready, needs review, error, so the Incoming page can show and filter them."""
from musicman_business.tags.io import write_tags
from musicman_business.tags.model import TagFields

COMPLETE = {"title": "T", "artist": "A", "album": "Al", "track_no": 1}


def _status(client, rel):
    items = client.get("/files", params={"root": "incoming"}).json()["items"]
    return next(f for f in items if f["rel_path"] == rel)


def _put(audio_samples, roots, rel, **tags):
    write_tags(audio_samples("x.mp3", dest_dir=roots.path("incoming"), as_name=rel), TagFields(**tags))


def test_scan_marks_a_file_with_every_library_tag_ready(client, roots, audio_samples):
    _put(audio_samples, roots, "ok.mp3", **COMPLETE)
    client.post("/scan/incoming")
    assert _status(client, "ok.mp3")["status"] == "ready"


def test_scan_marks_a_file_missing_a_library_tag_needs_review(client, roots, audio_samples):
    _put(audio_samples, roots, "notrack.mp3", title="T", artist="A", album="Al")
    client.post("/scan/incoming")
    assert _status(client, "notrack.mp3")["status"] == "needs_review"


def test_unreadable_file_is_listed_with_error_status_and_reason(client, roots):
    (roots.path("incoming") / "bad.mp3").write_bytes(b"\x00nope" * 50)
    client.post("/scan/incoming")
    rec = _status(client, "bad.mp3")
    assert rec["status"] == "error" and rec["info"]["error"]


def test_fixing_an_unreadable_file_clears_the_error(client, roots, audio_samples):
    bad = roots.path("incoming") / "bad.mp3"
    bad.write_bytes(b"\x00nope" * 50)
    client.post("/scan/incoming")
    bad.write_bytes(audio_samples("x.mp3").read_bytes())
    write_tags(bad, TagFields(**COMPLETE))
    client.post("/scan/incoming")
    assert _status(client, "bad.mp3")["status"] == "ready"


def test_saving_the_missing_tag_makes_the_file_ready(client, roots, audio_samples):
    _put(audio_samples, roots, "fix.mp3", title="T", artist="A", album="Al")
    client.post("/scan/incoming")
    fid = _status(client, "fix.mp3")["id"]
    r = client.put(f"/files/{fid}/tags", json={"fields": COMPLETE, "accepted_suggestion_ids": []})
    assert r.status_code == 200, r.text
    assert _status(client, "fix.mp3")["status"] == "ready"


def test_library_files_keep_library_status_after_a_save(client, roots, audio_samples):
    p = audio_samples("x.mp3", dest_dir=roots.path("music"), as_name="A/Al/01 - T.mp3")
    write_tags(p, TagFields(**COMPLETE))
    client.post("/scan/music")
    fid = client.get("/files", params={"root": "music"}).json()["items"][0]["id"]
    client.put(f"/files/{fid}/tags", json={"fields": COMPLETE | {"genre": "Pop"}, "accepted_suggestion_ids": []})
    assert client.get(f"/files/{fid}").json()["status"] == "library"


def test_files_moved_into_incoming_get_an_incoming_status(client, roots, audio_samples):
    _put(audio_samples, roots, "a.mp3", **COMPLETE)
    _put(audio_samples, roots, "b.mp3", title="T")
    client.post("/scan/incoming")
    for name in ("a.mp3", "b.mp3"):
        r = client.post("/fs/move", json={"root": "incoming", "path": name, "to_root": "incoming", "to_path": "sub"})
        assert r.status_code == 200, r.text
    assert _status(client, "sub/a.mp3")["status"] == "ready"
    assert _status(client, "sub/b.mp3")["status"] == "needs_review"


def test_editing_a_duplicate_keeps_it_a_duplicate(client, roots, audio_samples, lines):
    _put(audio_samples, roots, "a.mp3", **COMPLETE)
    _put(audio_samples, roots, "b.mp3", **COMPLETE)
    client.post("/scan/incoming")
    lines(client.post("/duplicates/detect"))
    fid = _status(client, "a.mp3")["id"]
    assert _status(client, "a.mp3")["status"] == "duplicate"
    r = client.put(f"/files/{fid}/tags", json={"fields": COMPLETE | {"genre": "Pop"}, "accepted_suggestion_ids": []})
    assert r.status_code == 200, r.text
    assert _status(client, "a.mp3")["status"] == "duplicate"


async def test_new_suggestions_keep_a_duplicate_a_duplicate():
    from musicman_business.routers.enrich import _needs_review
    patched = []

    class Data:
        async def patch_file(self, fid, **kw):
            patched.append(kw)

    class D:
        data = Data()
    await _needs_review(D(), {"id": 1, "root": "incoming", "status": "duplicate"})
    await _needs_review(D(), {"id": 2, "root": "incoming", "status": "ready"})
    assert patched == [{"status": "needs_review"}]
