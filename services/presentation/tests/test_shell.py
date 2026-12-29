import httpx


def test_health_ready_metrics_present(client, bus):
    bus.get("/health").mock(return_value=httpx.Response(200, json={"status": "ok"}))
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json()["checks"] == {"business": True}
    assert "http_requests_total" in client.get("/metrics").text


def test_root_redirects_to_incoming(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (302, 303, 307) and r.headers["location"] == "/incoming"


def test_request_id_forwarded_to_business(client, bus, rec):
    route = bus.get("/files").mock(return_value=httpx.Response(200, json={"items": [], "total": 0}))
    client.get("/incoming", headers={"X-Request-ID": "rid-7"})
    assert route.calls[0].request.headers["X-Request-ID"] == "rid-7"


def test_business_error_renders_banner_with_request_id(client, bus):
    bus.get("/files").mock(return_value=httpx.Response(500, json={"error": {
        "kind": "internal", "message": "Disk exploded", "detail": None, "request_id": "rid-1"}}))
    r = client.get("/incoming", headers={"X-Request-ID": "rid-1"})
    assert "Disk exploded" in r.text and "rid-1" in r.text and 'class="error-banner"' in r.text


def test_htmx_error_retargets_banner(client, bus):
    bus.post("/files/5/restore").mock(return_value=httpx.Response(409, json={"error": {
        "kind": "target_exists", "message": "Something already exists at x.mp3", "detail": None,
        "request_id": "r"}}))
    r = client.post("/removed/5/restore", headers={"HX-Request": "true"})
    assert r.status_code == 200 and r.headers["HX-Retarget"] == "#errors"
    assert "Something already exists" in r.text


def test_business_down_renders_service_down(client, bus):
    bus.get("/files").mock(side_effect=httpx.ConnectError("refused"))
    r = client.get("/incoming")
    assert r.status_code == 503 and "business service is unreachable" in r.text


def test_sse_relay_emits_progress_rows_summary(client, bus, nd, sse):
    bus.post("/library/move").mock(return_value=httpx.Response(200, text=nd(
        {"type": "item", "file_id": 1, "path": "a.mp3", "ok": True, "message": "Moved", "error": None},
        {"type": "item", "file_id": 2, "path": "b.mp3", "ok": False, "message": "Missing tags",
         "error": {"kind": "missing_tags", "message": "Missing tags", "detail": None, "request_id": "r"}},
        {"type": "item", "file_id": 3, "path": "c.mp3", "ok": True, "message": "Moved", "error": None},
        {"type": "summary", "done": 2, "failed": 1, "failures": [{"file_id": 2, "path": "b.mp3",
                                                                  "message": "Missing tags"}]})))
    start = client.post("/batch/start", data={"action": "move", "ids": ["1", "2", "3"]})
    assert 'sse-connect="/batch/stream/' in start.text
    token = start.text.split('sse-connect="/batch/stream/')[1].split('"')[0]
    events = sse(client.get(f"/batch/stream/{token}").text)
    names = [e[0] for e in events]
    assert names.count("progress") == 3 and names.count("row") == 3 and names[-1] == "done"
    assert "3 of 3" in [d for n, d in events if n == "progress"][-1]
    summary = next(d for n, d in events if n == "summary")
    assert "2 done, 1 failed" in summary and "b.mp3" in summary


def test_stream_token_single_use(client, bus, nd):
    bus.post("/files/remove").mock(return_value=httpx.Response(200, text=nd(
        {"type": "summary", "done": 0, "failed": 0, "failures": []})))
    start = client.post("/batch/start", data={"action": "remove", "ids": ["1"]})
    token = start.text.split('sse-connect="/batch/stream/')[1].split('"')[0]
    client.get(f"/batch/stream/{token}")
    assert "expired" in client.get(f"/batch/stream/{token}").text


def test_unexpected_error_shows_banner_for_htmx(client, bus):
    bus.get("/duplicates").mock(return_value=httpx.Response(200, json=[{"unexpected": "shape"}]))
    r = client.get("/duplicates", headers={"HX-Request": "true"})
    assert "error-banner" in r.text and r.headers.get("HX-Retarget") == "#errors"
    full = client.get("/duplicates")
    assert full.status_code == 500 and "error-banner" in full.text and "Request ID" in full.text


def test_pages_report_failed_requests_client_side(client, bus):
    bus.get("/files").mock(return_value=httpx.Response(200, json={"items": [], "total": 0}))
    r = client.get("/incoming")
    assert "htmx:responseError" in r.text and "htmx:sendError" in r.text


def test_sse_streams_open_gauge(client, bus, nd):
    from prometheus_client import REGISTRY
    seen = []

    def during(request):
        seen.append(REGISTRY.get_sample_value("musicman_sse_streams_open"))
        return httpx.Response(200, text=nd({"type": "summary", "done": 0, "failed": 0, "failures": []}))
    bus.post("/scan/incoming").mock(side_effect=during)
    start = client.post("/batch/start", data={"action": "scan", "root": "incoming"})
    token = start.text.split('sse-connect="/batch/stream/')[1].split('"')[0]
    client.get(f"/batch/stream/{token}")
    assert seen == [1.0] and REGISTRY.get_sample_value("musicman_sse_streams_open") == 0.0
    assert "musicman_sse_streams_open" in client.get("/metrics").text


def test_cross_site_posts_are_refused(client, bus):
    form = {"action": "scan", "root": "incoming"}
    r = client.post("/batch/start", data=form, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    ok = client.post("/batch/start", data=form, headers={"Origin": "http://testserver"})
    assert ok.status_code == 200 and "sse-connect" in ok.text


def test_allowed_origins_let_a_reverse_proxy_through(bus, monkeypatch):
    # a proxy that rewrites Host: the owner lists the address people type in the browser
    from fastapi.testclient import TestClient
    from musicman_presentation.main import build_app
    monkeypatch.setenv("ALLOWED_ORIGINS", "music.home.lan, https://other.lan:8443")
    form = {"action": "scan", "root": "incoming"}
    with TestClient(build_app("http://business"), raise_server_exceptions=False) as c:
        assert c.post("/batch/start", data=form, headers={"Origin": "https://music.home.lan"}).status_code == 200
        assert c.post("/batch/start", data=form, headers={"Origin": "https://other.lan:8443"}).status_code == 200
        assert c.post("/batch/start", data=form, headers={"Origin": "http://evil.example"}).status_code == 403


def test_pages_load_no_scripts_from_the_internet(client, bus):
    # the GUI must work from a browser on the home network even without internet access
    import re
    bus.get("/files").mock(return_value=httpx.Response(200, json={"items": [], "total": 0}))
    html = client.get("/incoming").text
    srcs = re.findall(r'<script[^>]*\bsrc="([^"]+)"', html)
    assert srcs and all(s.startswith("/static/") for s in srcs), srcs
    assert "/static/htmx.min.js" in srcs and "/static/sse.js" in srcs
    assert '<meta charset="utf-8">' in html


def test_bundled_scripts_are_served(client):
    for name in ("htmx.min.js", "sse.js"):
        r = client.get(f"/static/{name}")
        assert r.status_code == 200 and "javascript" in r.headers["content-type"], name
        assert len(r.content) > 1000
