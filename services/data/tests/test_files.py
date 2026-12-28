def test_upsert_inserts_then_updates_same_key(client, file_payload):
    first = client.post("/files/upsert", json=[file_payload()]).json()[0]
    assert first["status"] == "new" and first["tags"]["title"] == "T"
    second = client.post("/files/upsert", json=[file_payload(size=999, status="library")]).json()[0]
    assert second["id"] == first["id"] and second["size"] == 999 and second["status"] == "library"


def test_upsert_keeps_status_when_not_given(client, file_payload):
    client.post("/files/upsert", json=[file_payload(status="ready")])
    again = client.post("/files/upsert", json=[file_payload(size=5)]).json()[0]
    assert again["status"] == "ready"


def test_list_paginates_and_counts(client, file_payload):
    client.post("/files/upsert", json=[file_payload(f"f{i:03}.mp3") for i in range(150)])
    r = client.get("/files", params={"root": "incoming", "limit": 100}).json()
    assert len(r["items"]) == 100 and r["total"] == 150
    r2 = client.get("/files", params={"root": "incoming", "limit": 100, "offset": 100}).json()
    assert len(r2["items"]) == 50


def test_search_q_case_insensitive(client, file_payload):
    client.post("/files/upsert", json=[file_payload("x.mp3"),
                                       file_payload("y.mp3", tags={"title": "Other", "artist": "Z"})])
    r = client.get("/files", params={"q": "beatles"}).json()
    assert [i["rel_path"] for i in r["items"]] == ["x.mp3"]


def test_filter_status_and_album(client, file_payload):
    client.post("/files/upsert", json=[file_payload("x.mp3", status="ready"), file_payload("y.mp3")])
    assert client.get("/files", params={"status": "ready"}).json()["total"] == 1
    assert client.get("/files", params={"album_artist": "The Beatles", "album": "Al"}).json()["total"] == 2


def test_get_missing_404_shape(client, file_payload):
    r = client.get("/files/999")
    assert r.status_code == 404 and r.json()["error"]["kind"] == "not_found"


def test_patch_updates_fields(client, file_payload):
    rec = client.post("/files/upsert", json=[file_payload()]).json()[0]
    r = client.patch(f"/files/{rec['id']}", json={"root": "music", "rel_path": "AA/Al/01 - T.mp3",
                                                  "status": "library", "tags": {"title": "New"}}).json()
    assert r["root"] == "music" and r["tags"] == {"title": "New"} and r["status"] == "library"
    assert client.get("/files", params={"q": "new"}).json()["total"] == 1


def test_reconcile_marks_missing(client, file_payload):
    client.post("/files/upsert", json=[file_payload("a.mp3"), file_payload("b.mp3")])
    r = client.post("/files/reconcile", json={"root": "incoming", "present": ["a.mp3"]}).json()
    assert r == {"missing": 1}
    b = client.get("/files", params={"q": "b.mp3"}).json()["items"][0]
    assert b["status"] == "missing"


def test_index_returns_size_mtime(client, file_payload):
    client.post("/files/upsert", json=[file_payload("a.mp3", size=7, mtime=2.0)])
    assert client.get("/files/index", params={"root": "incoming"}).json() == {"a.mp3": [7, 2.0]}


def test_index_excludes_missing(client, file_payload):
    client.post("/files/upsert", json=[file_payload("a.mp3", status="missing")])
    assert client.get("/files/index", params={"root": "incoming"}).json() == {}


def test_ready_true_when_db_open(client, file_payload):
    assert client.get("/ready").json() == {"status": "ready", "checks": {"db": True}}


def test_patch_onto_a_missing_record_path_retires_it(client, file_payload):
    stale = client.post("/files/upsert", json=[file_payload("AA/Al/01 - T.mp3", root="music")]).json()[0]
    client.post("/files/reconcile", json={"root": "music", "present": []})
    rec = client.post("/files/upsert", json=[file_payload()]).json()[0]
    r = client.patch(f"/files/{rec['id']}", json={"root": "music", "rel_path": "AA/Al/01 - T.mp3"})
    assert r.status_code == 200, r.text
    assert client.get(f"/files/{stale['id']}").status_code == 404


def test_patch_onto_a_live_record_path_still_conflicts(client, file_payload):
    client.post("/files/upsert", json=[file_payload("AA/Al/01 - T.mp3", root="music")])
    rec = client.post("/files/upsert", json=[file_payload()]).json()[0]
    r = client.patch(f"/files/{rec['id']}", json={"root": "music", "rel_path": "AA/Al/01 - T.mp3"})
    assert r.status_code == 409


def test_albums_grouped_by_album_artist(client, file_payload):
    def lib(rel, **tags):
        return file_payload(rel, root="music", status="library", tags={"title": "T", **tags})
    client.post("/files/upsert", json=[lib("1.mp3", album_artist="AA", album="One"),
                                       lib("2.mp3", album_artist="AA", album="One"),
                                       lib("3.mp3", album_artist="AA", album="Two"),
                                       lib("4.mp3", artist="Solo", album="Three")])
    r = client.get("/files/albums", params={"root": "music", "status": "library"}).json()
    assert r == [{"album_artist": "AA", "album": "One", "tracks": 2}, {"album_artist": "AA", "album": "Two", "tracks": 1},
                 {"album_artist": "Solo", "album": "Three", "tracks": 1}]
    only = client.get("/files/albums", params={"root": "music", "album_artist": "Solo"}).json()
    assert [a["album"] for a in only] == ["Three"]


def test_search_ignores_case_beyond_ascii(client, file_payload):
    client.post("/files/upsert", json=[file_payload("x.mp3", tags={"title": "T", "artist": "Ólafur Arnalds"}),
                                       file_payload("y.mp3", tags={"title": "Other", "artist": "Z"})])
    r = client.get("/files", params={"q": "ólafur"}).json()
    assert [i["rel_path"] for i in r["items"]] == ["x.mp3"]


def test_search_ignores_accents(client, file_payload):
    client.post("/files/upsert", json=[file_payload("x.mp3", tags={"title": "Hoppípolla", "artist": "Sigur Rós"})])
    assert client.get("/files", params={"q": "hoppipolla"}).json()["total"] == 1
    assert client.get("/files", params={"q": "SIGUR ROS"}).json()["total"] == 1


def test_search_follows_tag_edits_and_moves(client, file_payload):
    fid = client.post("/files/upsert", json=[file_payload("x.mp3")]).json()[0]["id"]
    client.patch(f"/files/{fid}", json={"tags": {"title": "Ñandú"}, "rel_path": "Ríos/x.mp3"})
    assert client.get("/files", params={"q": "nandu"}).json()["total"] == 1
    assert client.get("/files", params={"q": "rios/"}).json()["total"] == 1
