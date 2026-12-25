import json

import httpx


def _group(rec):
    return [{"id": 4, "state": "open", "members": [
        {"file_id": 1, "suggested_winner": True, "reason": "FLAC beats MP3 320 kbps", "file": rec(1, "b.flac"),
         "label": "FLAC 16-bit/44.1 kHz", "missing": False, "duration": 200.0, "completeness": 5,
         "exact_copy": False},
        {"file_id": 2, "suggested_winner": False, "reason": "", "file": rec(2, "a.mp3"),
         "label": "MP3 320 kbps", "missing": False, "duration": 200.5, "completeness": 7, "exact_copy": False}]}]


def test_duplicates_winner_preselected_with_reason(client, bus, rec):
    bus.get("/duplicates").mock(return_value=httpx.Response(200, json=_group(rec)))
    r = client.get("/duplicates")
    assert "FLAC beats MP3 320 kbps" in r.text and "MP3 320 kbps" in r.text
    assert 'value="1" checked' in r.text and 'name="apply_merge"' in r.text


def test_resolve_posts_choice(client, bus, rec):
    route = bus.post("/duplicates/4/resolve").mock(return_value=httpx.Response(200, json=rec(2)))
    r = client.post("/duplicates/4/resolve", data={"winner_id": "2", "apply_merge": "1"})
    assert json.loads(route.calls[0].request.content) == {"winner_id": 2, "apply_merge": True}
    assert "Resolved" in r.text


def test_no_duplicates_message(client, bus):
    bus.get("/duplicates").mock(return_value=httpx.Response(200, json=[]))
    assert "No duplicates" in client.get("/duplicates").text


def test_resolve_without_a_choice_says_so(client, bus):
    route = bus.post("/duplicates/4/resolve").mock(return_value=httpx.Response(200, json={}))
    r = client.post("/duplicates/4/resolve", data={"apply_merge": "1"}, headers={"HX-Request": "true"})
    assert r.status_code == 200 and "error-banner" in r.text and "Choose" in r.text and not route.called


def test_member_card_shows_what_merge_would_copy(client, bus, rec):
    groups = _group(rec)
    groups[0]["members"][0]["merge_preview"] = ["genre", "composer", "cover"]
    bus.get("/duplicates").mock(return_value=httpx.Response(200, json=groups))
    r = client.get("/duplicates")
    assert "If kept, copies: genre, composer, cover" in r.text
