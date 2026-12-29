import io
import json

import httpx

ROOTS = [{"name": "incoming", "label": "Incoming", "writable": True},
         {"name": "music", "label": "Music library", "writable": True},
         {"name": "removed", "label": "Removed", "writable": True},
         {"name": "media", "label": "Removable media", "writable": True},
         {"name": "target:backup", "label": "Copy target: backup", "writable": True}]


def test_files_lists_roots_including_media(client, bus):
    bus.get("/fs/roots").mock(return_value=httpx.Response(200, json=ROOTS))
    bus.get("/fs/list").mock(return_value=httpx.Response(200, json={
        "root": "media", "path": "usb1", "dirs": ["Albums"], "files": [{"name": "a.mp3", "size": 2048, "mtime": 0}]}))
    r = client.get("/files", params={"root": "media", "path": "usb1"})
    assert "Removable media" in r.text and "Copy target: backup" in r.text
    assert "Albums" in r.text and 'value="media|usb1/a.mp3"' in r.text
    assert 'href="/files?root=media&amp;path=usb1/Albums"' in r.text


def test_copy_posts_destination(client, bus, nd, sse):
    route = bus.post("/fs/copy").mock(return_value=httpx.Response(200, text=nd(
        {"type": "summary", "done": 1, "failed": 0, "failures": []})))
    start = client.post("/batch/start", data={"action": "copy", "items": ["music|AA"], "to_root": "media",
                                              "to_path": "usb1"})
    token = start.text.split('sse-connect="/batch/stream/')[1].split('"')[0]
    client.get(f"/batch/stream/{token}")
    assert json.loads(route.calls[0].request.content) == {
        "items": [{"root": "music", "path": "AA"}], "to_root": "media", "to_path": "usb1"}


def test_move_runs_as_a_batch_with_progress(client, bus):
    from musicman_presentation.pages.batch import _body
    from starlette.datastructures import FormData
    bus.get("/fs/roots").mock(return_value=httpx.Response(200, json=[{"name": "incoming", "label": "Incoming"},
                                                                     {"name": "music", "label": "Library"}]))
    bus.get("/fs/list").mock(return_value=httpx.Response(200, json={"dirs": ["Al"], "files": []}))
    page = client.get("/files", params={"root": "incoming"}).text
    assert '"action": "fs-move"' in page
    form = FormData([("items", "incoming|Al"), ("items", "incoming|b.mp3"), ("to_root", "music"), ("to_path", "x")])
    assert _body("fs-move", form) == ("/fs/move/batch", {"items": [{"root": "incoming", "path": "Al"},
                                                                   {"root": "incoming", "path": "b.mp3"}],
                                                         "to_root": "music", "to_path": "x"}, None)


def test_rescan_buttons_ask_for_history_and_the_automatic_scan_does_not(client, bus):
    from musicman_presentation.pages.batch import _body
    from starlette.datastructures import FormData
    assert _body("scan", FormData([("root", "music"), ("manual", "1")]))[0] == "/scan/music?manual=true"
    assert _body("scan", FormData([("root", "incoming")]))[0] == "/scan/incoming"
    bus.get("/library/albums").mock(return_value=httpx.Response(200, json=[]))
    assert '"manual": "1"' in client.get("/library").text


def test_removed_lists_with_restore(client, bus, rec):
    route = bus.get("/files").mock(return_value=httpx.Response(200, json={"items": [
        rec(5, "incoming/a.mp3") | {"root": "removed", "status": "removed", "original_root": "incoming",
                                    "original_rel_path": "a.mp3", "updated_at": "2026-12-24T10:00:00Z"}],
        "total": 1}))
    r = client.get("/removed")
    assert dict(route.calls[0].request.url.params)["root"] == "removed"
    assert "incoming/a.mp3" in r.text and 'hx-post="/removed/5/restore"' in r.text


def test_removed_restore_conflict_shows_banner(client, bus):
    bus.post("/files/5/restore").mock(return_value=httpx.Response(409, json={"error": {
        "kind": "target_exists", "message": "Something already exists at a.mp3", "detail": None,
        "request_id": "r9"}}))
    r = client.post("/removed/5/restore", headers={"HX-Request": "true", "X-Request-ID": "r9"})
    assert "Something already exists" in r.text and "r9" in r.text


def test_restore_onto_a_taken_path_offers_rename_replace_or_cancel(client, bus):
    bus.post("/files/5/restore").mock(return_value=httpx.Response(409, json={"error": {
        "kind": "restore_conflict", "message": "Something else is now at incoming/a.mp3",
        "detail": {"path": "incoming/a.mp3", "rename_to": "incoming/a (1).mp3"}, "request_id": "r9"}}))
    r = client.post("/removed/5/restore", headers={"HX-Request": "true"})
    assert "Something else is now at incoming/a.mp3" in r.text
    assert 'hx-post="/removed/5/restore?on_conflict=rename"' in r.text and "incoming/a (1).mp3" in r.text
    assert 'hx-post="/removed/5/restore?on_conflict=replace"' in r.text
    assert "Cancel" in r.text


def test_restore_choice_is_sent_to_business(client, bus):
    route = bus.post("/files/5/restore").mock(return_value=httpx.Response(200, json={
        "id": 5, "root": "incoming", "rel_path": "a (1).mp3"}))
    r = client.post("/removed/5/restore", params={"on_conflict": "rename"})
    assert json.loads(route.calls[0].request.content) == {"on_conflict": "rename"}
    assert "Restored to incoming/a (1).mp3" in r.text


def test_activity_filters_passed_through(client, bus):
    route = bus.get("/activity").mock(return_value=httpx.Response(200, json={"items": [
        {"id": 1, "ts": "2026-12-24T10:00:00Z", "action": "move_to_library", "file_id": 3, "src": "incoming/a.mp3",
         "dst": "music/AA/Al/01 - a.mp3", "outcome": "failed", "error": "No space", "request_id": "rid-3"}],
        "total": 1}))
    r = client.get("/activity", params={"action": "move_to_library", "outcome": "failed", "page": 2})
    params = dict(route.calls[0].request.url.params)
    assert params["action"] == "move_to_library" and params["outcome"] == "failed" and params["offset"] == "100"
    assert "No space" in r.text and "rid-3" in r.text


def test_upload_form_on_incoming(client, bus):
    bus.get("/files").mock(return_value=httpx.Response(200, json={"items": [], "total": 0}))
    r = client.get("/incoming")
    assert 'hx-post="/upload"' in r.text and 'type="file"' in r.text and "multipart/form-data" in r.text


def test_upload_forwards_multipart(client, bus):
    route = bus.post("/upload").mock(return_value=httpx.Response(200, json={"results": [
        {"ok": True, "path": "uploads/2026-12-25/s.mp3", "file_id": 1, "error": None},
        {"ok": False, "path": "uploads/2026-12-25/x.txt", "file_id": None,
         "error": {"kind": "unsupported_format", "message": "Not a supported audio file: x.txt",
                   "detail": None, "request_id": "r"}}]}))
    r = client.post("/upload", files=[("files", ("s.mp3", io.BytesIO(b"abc"), "audio/mpeg")),
                                      ("files", ("x.txt", io.BytesIO(b"x"), "text/plain"))])
    body = route.calls[0].request.content
    assert b'filename="s.mp3"' in body and b"abc" in body
    assert "1 uploaded" in r.text and "Not a supported audio file" in r.text


def test_upload_streams_files_instead_of_reading_them_whole(client, bus, monkeypatch):
    from starlette.datastructures import UploadFile

    async def no_read(self, size=-1):
        raise AssertionError("upload read whole into memory")
    monkeypatch.setattr(UploadFile, "read", no_read)
    route = bus.post("/upload").mock(return_value=httpx.Response(200, json={"results": [
        {"ok": True, "path": "uploads/2026-12-25/s.mp3", "file_id": 1, "error": None}]}))
    r = client.post("/upload", files=[("files", ("s.mp3", io.BytesIO(b"abc" * 1000), "audio/mpeg"))])
    assert r.status_code == 200 and b"abc" * 1000 in route.calls[0].request.content


def test_cancelling_a_restore_choice_brings_back_the_restore_button(client):
    r = client.get("/removed/5/restore-button")
    assert 'hx-post="/removed/5/restore"' in r.text and "Restore" in r.text
