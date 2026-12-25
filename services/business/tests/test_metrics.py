from musicman_business.tags.io import write_tags
from musicman_business.tags.model import TagFields
from prometheus_client import REGISTRY

GOOD = {"title": "Song", "artist": "A", "album_artist": "AA", "album": "Al", "track_no": 1}


def _v(name, **labels):
    return REGISTRY.get_sample_value(name, labels) or 0.0


def test_business_metrics_count_files_actions_batches_and_groups(client, audio_samples, roots, lines):
    before = {"scanned": _v("musicman_files_scanned_total", root="incoming"),
              "moves": _v("musicman_file_actions_total", action="move_to_library", outcome="ok"),
              "batches": _v("musicman_batch_seconds_count"),
              "items": _v("musicman_batch_items_sum"),
              "groups": _v("musicman_duplicate_groups_found_total")}
    for rel, name in (("a.mp3", "x_128.mp3"), ("b.mp3", "x.mp3")):
        write_tags(audio_samples(name, dest_dir=roots.path("incoming"), as_name=rel), TagFields(**GOOD))
    lines(client.post("/scan/incoming"))
    lines(client.post("/duplicates/detect"))
    fid = client.get("/files", params={"q": "a.mp3"}).json()["items"][0]["id"]
    lines(client.post("/library/move", json={"file_ids": [fid]}))
    assert _v("musicman_files_scanned_total", root="incoming") - before["scanned"] == 2
    assert _v("musicman_file_actions_total", action="move_to_library", outcome="ok") - before["moves"] == 1
    assert _v("musicman_batch_seconds_count") - before["batches"] == 3
    assert _v("musicman_batch_items_sum") - before["items"] == 2 + 1 + 1
    assert _v("musicman_duplicate_groups_found_total") - before["groups"] == 1
    assert "musicman_file_actions_total" in client.get("/metrics").text


def test_scan_summary_goes_into_activity(client, audio_samples, roots, lines):
    write_tags(audio_samples("x.mp3", dest_dir=roots.path("incoming"), as_name="a.mp3"), TagFields(**GOOD))
    lines(client.post("/scan/incoming"))
    items = client.get("/activity", params={"action": "scan"}).json()["items"]
    assert len(items) == 1 and items[0]["outcome"] == "ok" and "1 read" in items[0]["src"]
