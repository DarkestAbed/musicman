import httpx


def test_library_paginates_and_searches(client, bus, rec):
    route = bus.get("/files").mock(return_value=httpx.Response(200, json={
        "items": [rec(1) | {"root": "music", "status": "library"}], "total": 250}))
    r = client.get("/library", params={"q": "beat", "page": 2})
    params = dict(route.calls[0].request.url.params)
    assert params["root"] == "music" and params["offset"] == "100" and params["q"] == "beat"
    assert "Page 2 of 3" in r.text and 'value="beat"' in r.text


def test_library_album_filter_links(client, bus, rec):
    route = bus.get("/files").mock(return_value=httpx.Response(200, json={"items": [], "total": 0}))
    client.get("/library", params={"album_artist": "AA", "album": "Al"})
    params = dict(route.calls[0].request.url.params)
    assert params["album_artist"] == "AA" and params["album"] == "Al"


def test_reorganise_preview_rendered(client, bus):
    bus.post("/library/reorganise/preview").mock(return_value=httpx.Response(200, json={
        "moves": [{"file_id": 1, "from": "misc/a.mp3", "to": "AA/Al/01 - A.mp3"}],
        "unplaceable": [{"file_id": 2, "path": "misc/b.mp3", "missing": ["album"]}],
        "collisions": [{"file_id": 3, "path": "misc/c.mp3", "to": "AA/Al/01 - A.mp3", "with_file_id": 1}]}))
    r = client.get("/library/reorganise")
    assert "misc/a.mp3" in r.text and "AA/Al/01 - A.mp3" in r.text and "album" in r.text
    assert "misc/c.mp3" in r.text and '"action": "reorganise"' in r.text


ALBUMS = [{"album_artist": "AA", "album": "One", "tracks": 10}, {"album_artist": "AA", "album": "Two", "tracks": 8},
          {"album_artist": "Björk", "album": "Post", "tracks": 11}]


def test_library_opens_on_album_artists(client, bus):
    bus.get("/library/albums").mock(return_value=httpx.Response(200, json=ALBUMS))
    r = client.get("/library")
    assert 'href="/library?album_artist=AA"' in r.text and "2 albums" in r.text
    assert 'href="/library?album_artist=Bj%C3%B6rk"' in r.text


def test_album_artist_lists_albums_with_scoped_reorganise(client, bus):
    route = bus.get("/library/albums").mock(return_value=httpx.Response(200, json=ALBUMS[:2]))
    r = client.get("/library", params={"album_artist": "AA"})
    assert dict(route.calls[0].request.url.params)["album_artist"] == "AA"
    assert 'href="/library?album_artist=AA&amp;album=One"' in r.text and "10 tracks" in r.text
    assert 'href="/library/reorganise?album_artist=AA"' in r.text


def test_album_artists_have_checkboxes_and_copy_button(client, bus):
    bus.get("/library/albums").mock(return_value=httpx.Response(200, json=[
        {"album_artist": "AC/DC", "album": "Back in Black", "tracks": 10}]))
    r = client.get("/library")
    assert 'name="album_artist_sel" value="AC/DC"' in r.text
    assert "Copy selected to a drive" in r.text and 'action="/copy"' in r.text


def test_albums_have_checkboxes(client, bus):
    bus.get("/library/albums").mock(return_value=httpx.Response(200, json=ALBUMS[:2]))
    r = client.get("/library", params={"album_artist": "AA"})
    assert 'name="album_sel" value=\'["AA", "One"]\'' in r.text
    assert "Copy selected to a drive" in r.text


def test_track_list_offers_select_all_matches(client, bus, rec):
    bus.get("/files").mock(return_value=httpx.Response(200, json={
        "items": [rec(1) | {"root": "music", "status": "library"}], "total": 250}))
    r = client.get("/library", params={"q": "beat"})
    assert "Select all 250 matches" in r.text and 'name="all_matches"' in r.text
    assert 'name="q" value="beat"' in r.text and 'formaction="/copy"' in r.text


def test_album_artist_and_album_lists_have_select_all(client, bus):
    bus.get("/library/albums").mock(return_value=httpx.Response(200, json=ALBUMS[:2]))
    for params, name in (({}, "album_artist_sel"), ({"album_artist": "AA"}, "album_sel")):
        r = client.get("/library", params=params)
        assert f"input[name={name}]" in r.text and "Select all" in r.text
