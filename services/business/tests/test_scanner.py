import os

import pytest
from musicman_business.tags.io import write_tags
from musicman_business.tags.model import TagFields
from musicman_common.errors import AppError


def _tagged(audio_samples, roots, name="x.mp3", rel="a/x.mp3", **tags):
    p = audio_samples(name, dest_dir=roots.path("incoming"), as_name=rel)
    write_tags(p, TagFields(**({"title": "T", "artist": "A", "album": "Al"} | tags)))
    return p


def test_scan_adds_new_files(client, roots, audio_samples, lines):
    _tagged(audio_samples, roots)
    _tagged(audio_samples, roots, "x.flac", "b/y.flac", title="Y")
    out = lines(client.post("/scan/incoming"))
    assert out[-1] == {"type": "summary", "done": 2, "failed": 0, "failures": []}
    files = client.get("/files", params={"root": "incoming"}).json()
    assert files["total"] == 2
    rec = next(f for f in files["items"] if f["rel_path"] == "b/y.flac")
    assert rec["status"] == "needs_review" and rec["tags"]["title"] == "Y" and rec["info"]["lossless"] is True


def test_rescan_skips_unchanged(client, roots, audio_samples, lines, monkeypatch):
    _tagged(audio_samples, roots)
    client.post("/scan/incoming")
    import musicman_business.scanner as sc
    calls = []
    real = sc.read_tags
    monkeypatch.setattr(sc, "read_tags", lambda p: calls.append(p) or real(p))
    out = lines(client.post("/scan/incoming"))
    assert calls == [] and out[-1]["done"] == 0


def test_changed_mtime_rescanned(client, roots, audio_samples, lines):
    p = _tagged(audio_samples, roots)
    client.post("/scan/incoming")
    write_tags(p, TagFields(title="Changed"))
    os.utime(p, (1, 1))
    out = lines(client.post("/scan/incoming"))
    assert out[-1]["done"] == 1
    assert client.get("/files", params={"q": "changed"}).json()["total"] == 1


def test_vanished_marked_missing(client, roots, audio_samples):
    p = _tagged(audio_samples, roots)
    client.post("/scan/incoming")
    p.unlink()
    client.post("/scan/incoming")
    assert client.get("/files").json()["items"][0]["status"] == "missing"


def test_unreadable_file_reported_and_scan_continues(client, roots, audio_samples, lines):
    _tagged(audio_samples, roots)
    (roots.path("incoming") / "bad.mp3").write_bytes(b"\x00nope" * 50)
    out = lines(client.post("/scan/incoming"))
    bad = next(x for x in out if x["type"] == "item" and not x["ok"])
    assert bad["error"]["kind"] == "unreadable" and bad["path"] == "bad.mp3"
    assert out[-1]["done"] == 1 and out[-1]["failed"] == 1


def test_non_audio_and_temp_files_ignored(client, roots, lines):
    (roots.path("incoming") / "cover.jpg").write_bytes(b"x")
    (roots.path("incoming") / ".a.mp3.musicman-tmp").write_bytes(b"x")
    assert lines(client.post("/scan/incoming"))[-1]["done"] == 0


def test_music_scan_sets_library_status(client, roots, audio_samples):
    audio_samples("x.mp3", dest_dir=roots.path("music"), as_name="AA/Al/01 - T.mp3")
    client.post("/scan/music")
    assert client.get("/files", params={"root": "music"}).json()["items"][0]["status"] == "library"


def test_scan_unknown_root_rejected(client):
    r = client.post("/scan/removed")
    assert r.status_code == 400 and r.json()["error"]["kind"] == "invalid_root"


async def test_require_file_missing_marks_and_raises(settings, data, roots):
    from musicman_business.deps import Deps
    from musicman_business.scanner import require_file
    rec = (await data.upsert_files([{"root": "incoming", "rel_path": "gone.mp3"}]))[0]
    with pytest.raises(AppError) as e:
        await require_file(Deps(settings, roots, data), rec)
    assert e.value.kind == "file_missing" and e.value.status == 404
    assert (await data.get_file(rec["id"]))["status"] == "missing"


def test_ready_ok(client):
    r = client.get("/ready").json()
    assert r["status"] == "ready" and r["checks"]["data"] is True


def test_ready_false_when_root_missing(client, roots):
    roots.path("removed").rmdir()
    r = client.get("/ready")
    assert r.status_code == 503 and r.json()["checks"]["removed"] is False


def test_files_passthrough_404(client):
    r = client.get("/files/999")
    assert r.status_code == 404 and r.json()["error"]["kind"] == "not_found"


def test_non_utf8_filename_is_a_row_error_and_scan_continues(client, roots, audio_samples, lines):
    import os
    good = _tagged(audio_samples, roots)
    bad = os.path.join(os.fsencode(roots.path("incoming")), b"caf\xe9.mp3")
    with open(bad, "wb") as fh:
        fh.write(good.read_bytes())
    r = client.post("/scan/incoming")
    assert r.status_code == 200
    out = lines(r)
    assert out[-1]["done"] == 1 and out[-1]["failed"] == 1, out
    assert "caf" in out[-1]["failures"][0]["path"] and "rename" in out[-1]["failures"][0]["message"].lower()
    assert client.get("/files", params={"root": "incoming"}).json()["total"] == 1
