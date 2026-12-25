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
