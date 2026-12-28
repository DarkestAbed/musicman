import httpx


def test_incoming_lists_files_with_quality_label(client, bus, rec):
    bus.get("/files").mock(return_value=httpx.Response(200, json={"items": [rec(1)], "total": 1}))
    r = client.get("/incoming")
    assert r.status_code == 200
    assert "FLAC 24-bit/96 kHz" in r.text and "Song" in r.text and 'value="1"' in r.text


def test_incoming_asks_business_for_incoming_only(client, bus):
    route = bus.get("/files").mock(return_value=httpx.Response(200, json={"items": [], "total": 0}))
    client.get("/incoming", params={"page": 2})
    params = dict(route.calls[0].request.url.params)
    assert params["root"] == "incoming" and params["offset"] == "100"
    assert "missing" not in params["status"]


def test_enrich_over_50_shows_warning(client):
    r = client.post("/batch/start", data={"action": "enrich", "ids": [str(i) for i in range(51)]})
    assert "51 files" in r.text and "one request per second" in r.text and "sse-connect" not in r.text
    r2 = client.post("/batch/start", data={"action": "enrich", "ids": [str(i) for i in range(51)],
                                            "confirm": "1"})
    assert "sse-connect" in r2.text


def test_batch_without_selection_says_so(client):
    r = client.post("/batch/start", data={"action": "move"})
    assert "Select at least one file" in r.text


def test_scan_batch_needs_no_ids(client):
    r = client.post("/batch/start", data={"action": "scan", "root": "incoming"})
    assert "sse-connect" in r.text


def test_opening_incoming_starts_a_scan(client, bus):
    bus.get("/files").mock(return_value=httpx.Response(200, json={"items": [], "total": 0}))
    r = client.get("/incoming")
    assert 'hx-trigger="load"' in r.text and '"action": "scan", "root": "incoming"' in r.text


def test_batch_summary_offers_a_refresh(client, bus, nd):
    from fasthtml.common import to_xml
    from musicman_presentation.components.progress import summary_view
    assert "Refresh" in to_xml(summary_view({"done": 3, "failed": 0, "failures": []}))


def test_unreadable_file_shows_its_reason_instead_of_a_quality(client, bus):
    bad = {"id": 7, "root": "incoming", "rel_path": "bad.mp3", "status": "error",
           "info": {"error": "Couldn't read bad.mp3: unknown audio data"}, "tags": {}}
    bus.get("/files").mock(return_value=httpx.Response(200, json={"items": [bad], "total": 1}))
    r = client.get("/incoming")
    assert "Couldn&#x27;t read bad.mp3: unknown audio data" in r.text or "Couldn't read bad.mp3" in r.text
    assert "kbps" not in r.text


def test_incoming_filters_by_status(client, bus):
    route = bus.get("/files").mock(return_value=httpx.Response(200, json={"items": [], "total": 0}))
    r = client.get("/incoming", params={"status": "needs_review"})
    assert route.calls[0].request.url.params["status"] == "needs_review"
    for label in ("Needs review", "Ready", "Duplicate", "Error"):
        assert label in r.text


def test_incoming_status_filter_ignores_unknown_values(client, bus):
    route = bus.get("/files").mock(return_value=httpx.Response(200, json={"items": [], "total": 0}))
    client.get("/incoming", params={"status": "removed"})
    assert "needs_review" in route.calls[0].request.url.params["status"]
