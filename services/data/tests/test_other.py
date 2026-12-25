def _file(client, file_payload, rel="a.mp3"):
    return client.post("/files/upsert", json=[file_payload(rel)]).json()[0]["id"]


def test_pending_suggestion_replaced_per_source(client, file_payload):
    fid = _file(client, file_payload)
    s1 = client.post("/suggestions", json={"file_id": fid, "source": "cleanup", "fields": {"title": "A"}}).json()
    s2 = client.post("/suggestions", json={"file_id": fid, "source": "cleanup", "fields": {"title": "B"}}).json()
    client.post("/suggestions", json={"file_id": fid, "source": "musicbrainz", "fields": {"title": "C"},
                                      "candidates": [{"id": "r1"}]})
    pending = client.get("/suggestions", params={"file_id": fid}).json()
    assert {s["source"]: s["fields"]["title"] for s in pending} == {"cleanup": "B", "musicbrainz": "C"}
    assert s1["id"] != s2["id"] and s2["state"] == "pending"


def test_suggestion_state_change(client, file_payload):
    fid = _file(client, file_payload)
    s = client.post("/suggestions", json={"file_id": fid, "source": "cleanup", "fields": {}}).json()
    assert client.patch(f"/suggestions/{s['id']}", json={"state": "accepted"}).json()["state"] == "accepted"
    assert client.get("/suggestions", params={"file_id": fid}).json() == []


def test_invalid_source_rejected(client, file_payload):
    fid = _file(client, file_payload)
    r = client.post("/suggestions", json={"file_id": fid, "source": "nope", "fields": {}})
    assert r.status_code == 422 and r.json()["error"]["kind"] == "invalid_request"


def test_group_merges_existing_member(client, file_payload):
    a, b, c = (_file(client, file_payload, f"{x}.mp3") for x in "abc")
    g1 = client.post("/duplicate-groups", json={"members": [
        {"file_id": a, "suggested_winner": True, "reason": "FLAC beats MP3"},
        {"file_id": b, "suggested_winner": False, "reason": ""}]}).json()
    g2 = client.post("/duplicate-groups", json={"members": [
        {"file_id": b, "suggested_winner": False, "reason": ""},
        {"file_id": c, "suggested_winner": False, "reason": ""}]}).json()
    assert g2["id"] == g1["id"]
    assert sorted(m["file_id"] for m in g2["members"]) == [a, b, c]
    assert len(client.get("/duplicate-groups", params={"state": "open"}).json()) == 1


def test_group_resolve(client, file_payload):
    a, b = (_file(client, file_payload, f"{x}.mp3") for x in "ab")
    g = client.post("/duplicate-groups", json={"members": [{"file_id": a}, {"file_id": b}]}).json()
    client.patch(f"/duplicate-groups/{g['id']}", json={"state": "resolved"})
    assert client.get("/duplicate-groups", params={"state": "open"}).json() == []
    assert client.get(f"/duplicate-groups/{g['id']}").json()["state"] == "resolved"


def test_activity_newest_first_and_filter(client):
    for i, outcome in enumerate(["ok", "failed", "ok"]):
        client.post("/activity", json={"action": "move", "file_id": i, "src": "a", "dst": "b",
                                       "outcome": outcome, "request_id": f"r{i}"})
    client.post("/activity", json={"action": "tag_write", "outcome": "ok", "request_id": "r9"})
    items = client.get("/activity").json()["items"]
    assert [i["request_id"] for i in items] == ["r9", "r2", "r1", "r0"]
    failed = client.get("/activity", params={"action": "move", "outcome": "failed"}).json()
    assert failed["total"] == 1 and failed["items"][0]["request_id"] == "r1"
    assert client.get("/activity", params={"file_id": 2}).json()["total"] == 1


def test_metrics_has_db_size_and_rows(client, file_payload):
    _file(client, file_payload)
    text = client.get("/metrics").text
    assert "musicman_db_size_bytes" in text
    assert 'musicman_rows{table="files"} 1.0' in text
    assert "musicman_db_query_seconds" in text
