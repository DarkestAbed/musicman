import io

from musicman_business.tags.io import write_tags
from musicman_business.tags.model import TagFields


def test_roots_listed(client, roots):
    (roots.settings.targets_dir / "usb-backup").mkdir()
    names = {r["name"]: r for r in client.get("/fs/roots").json()}
    assert {"incoming", "music", "removed", "media", "target:usb-backup"} <= set(names)
    assert names["media"]["label"] == "Removable media" and names["music"]["writable"] is True


def test_fs_list(client, roots):
    (roots.path("incoming") / "dir").mkdir()
    (roots.path("incoming") / "a.mp3").write_bytes(b"12345")
    (roots.path("incoming") / ".x.musicman-tmp").write_bytes(b"1")
    r = client.get("/fs/list", params={"root": "incoming", "path": ""}).json()
    assert r["dirs"] == ["dir"] and [f["name"] for f in r["files"]] == ["a.mp3"] and r["files"][0]["size"] == 5


def test_fs_list_rejects_escape(client):
    r = client.get("/fs/list", params={"root": "incoming", "path": "../.."})
    assert r.status_code == 400 and r.json()["error"]["kind"] == "path_outside_roots"


def test_copy_to_target_keeps_source(client, roots, lines):
    (roots.settings.targets_dir / "backup").mkdir()
    (roots.path("music") / "AA").mkdir()
    (roots.path("music") / "AA" / "s.mp3").write_bytes(b"x")
    out = lines(client.post("/fs/copy", json={"items": [{"root": "music", "path": "AA"}],
                                              "to_root": "target:backup", "to_path": ""}))
    assert out[-1]["done"] == 1
    assert (roots.settings.targets_dir / "backup" / "AA" / "s.mp3").exists()
    assert (roots.path("music") / "AA" / "s.mp3").exists()


def test_copy_to_media_hotplug_dir(client, roots, lines):
    (roots.path("incoming") / "a.mp3").write_bytes(b"x")
    (roots.path("media") / "usb1").mkdir()  # appeared after the app started
    out = lines(client.post("/fs/copy", json={"items": [{"root": "incoming", "path": "a.mp3"}],
                                              "to_root": "media", "to_path": "usb1"}))
    assert out[-1]["done"] == 1 and (roots.path("media") / "usb1" / "a.mp3").exists()


def test_copy_existing_target_is_row_error(client, roots, lines):
    (roots.path("incoming") / "a.mp3").write_bytes(b"x")
    (roots.path("media") / "a.mp3").write_bytes(b"old")
    out = lines(client.post("/fs/copy", json={"items": [{"root": "incoming", "path": "a.mp3"}],
                                              "to_root": "media", "to_path": ""}))
    assert out[0]["error"]["kind"] == "target_exists" and (roots.path("media") / "a.mp3").read_bytes() == b"old"


def test_move_updates_db_record(client, roots, audio_samples):
    p = audio_samples("x.mp3", dest_dir=roots.path("incoming"), as_name="a.mp3")
    write_tags(p, TagFields(title="T"))
    client.post("/scan/incoming")
    r = client.post("/fs/move", json={"root": "incoming", "path": "a.mp3", "to_root": "incoming", "to_path": "sub"})
    assert r.status_code == 200, r.text
    assert (roots.path("incoming") / "sub" / "a.mp3").exists() and not p.exists()
    assert client.get("/files").json()["items"][0]["rel_path"] == "sub/a.mp3"


def test_move_folder_updates_records(client, roots, audio_samples):
    for n in ("1", "2"):
        p = audio_samples("x.mp3", dest_dir=roots.path("incoming"), as_name=f"alb/{n}.mp3")
        write_tags(p, TagFields(title=n))
    client.post("/scan/incoming")
    r = client.post("/fs/move", json={"root": "incoming", "path": "alb", "to_root": "music", "to_path": ""})
    assert r.status_code == 200, r.text
    recs = client.get("/files").json()["items"]
    assert sorted((f["root"], f["rel_path"], f["status"]) for f in recs) == \
        [("music", "alb/1.mp3", "library"), ("music", "alb/2.mp3", "library")]


def test_move_into_removed_refused(client, roots):
    (roots.path("incoming") / "a.mp3").write_bytes(b"x")
    r = client.post("/fs/move", json={"root": "incoming", "path": "a.mp3", "to_root": "removed", "to_path": ""})
    assert r.status_code == 400 and r.json()["error"]["kind"] == "use_remove"


def test_upload_lands_in_incoming_and_scanned(client, roots, audio_samples):
    data = audio_samples("x.mp3").read_bytes()
    r = client.post("/upload", files=[("files", ("new song.mp3", io.BytesIO(data), "audio/mpeg"))])
    assert r.status_code == 200, r.text
    res = r.json()["results"][0]
    assert res["ok"] and res["path"].startswith("uploads/") and res["path"].endswith("/new song.mp3")
    assert (roots.path("incoming") / res["path"]).read_bytes() == data
    assert client.get("/files", params={"root": "incoming"}).json()["total"] == 1


def test_upload_rejects_non_audio(client, roots):
    r = client.post("/upload", files=[("files", ("evil.sh", io.BytesIO(b"rm -rf"), "text/plain"))])
    assert r.json()["results"][0]["ok"] is False
    assert r.json()["results"][0]["error"]["kind"] == "unsupported_format"
    assert not any(roots.path("incoming").rglob("evil.sh"))


def test_upload_name_traversal_neutralised(client, roots, audio_samples):
    data = audio_samples("x.mp3").read_bytes()
    r = client.post("/upload", files=[("files", ("../../x.mp3", io.BytesIO(data), "audio/mpeg"))])
    res = r.json()["results"][0]
    assert res["ok"] and res["path"].startswith("uploads/") and res["path"].endswith("/x.mp3")
    assert res["path"].count("/") == 2 and (roots.path("incoming") / res["path"]).is_file()


def test_upload_long_name_keeps_extension(client, roots, audio_samples):
    data = audio_samples("x.mp3").read_bytes()
    r = client.post("/upload", files=[("files", ("é" * 120 + ".mp3", io.BytesIO(data), "audio/mpeg"))])
    res = r.json()["results"][0]
    assert res["ok"], res
    assert res["path"].endswith(".mp3") and len(res["path"].rsplit("/", 1)[1].encode()) <= 200


def test_upload_disk_full_reports_per_file(client, roots, audio_samples, monkeypatch):
    import errno

    from musicman_business.routers import fs
    data = audio_samples("x.mp3").read_bytes()
    real = fs._write_upload

    def flaky(upload, dst):
        if dst.name == "b.mp3":
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(upload, dst)
    monkeypatch.setattr(fs, "_write_upload", flaky)
    r = client.post("/upload", files=[("files", ("a.mp3", io.BytesIO(data), "audio/mpeg")),
                                      ("files", ("b.mp3", io.BytesIO(data), "audio/mpeg"))])
    assert r.status_code == 200, r.text
    a, b = r.json()["results"]
    assert a["ok"] and not b["ok"] and "space" in b["error"]["message"].lower()


def test_upload_reaches_disk_before_reporting_ok(client, roots, audio_samples, fsynced):
    data = audio_samples("x.mp3").read_bytes()
    res = client.post("/upload", files=[("files", ("d.mp3", io.BytesIO(data), "audio/mpeg"))]).json()["results"][0]
    dst = roots.path("incoming") / res["path"]
    assert dst.stat().st_ino in fsynced and dst.parent.stat().st_ino in fsynced
