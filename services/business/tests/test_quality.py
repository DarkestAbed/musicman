from musicman_business.duplicates import find_duplicates, merge_fields, normalise
from musicman_business.quality import completeness, label, quality_key, winner_reason
from musicman_business.tags.model import AudioInfo, TagFields

FLAC16 = AudioInfo(format="flac", codec="flac", lossless=True, sample_rate=44100, bit_depth=16, duration=200)
FLAC24 = AudioInfo(format="flac", codec="flac", lossless=True, sample_rate=96000, bit_depth=24, duration=200)
MP3_320 = AudioInfo(format="mp3", codec="mp3", lossless=False, bitrate=320000, sample_rate=44100, duration=200)
MP3_128 = AudioInfo(format="mp3", codec="mp3", lossless=False, bitrate=128000, sample_rate=44100, duration=200)
RICH = TagFields(title="T", artist="A", album_artist="AA", album="Al", track_no=1, track_total=9, date="2000",
                 genre="Rock", mb_recording_id="r1")
BARE = TagFields(title="T")


def test_flac_beats_mp3_320():
    assert quality_key(FLAC16, BARE) > quality_key(MP3_320, RICH)


def test_24_96_beats_16_44():
    assert quality_key(FLAC24, BARE) > quality_key(FLAC16, RICH)


def test_320_beats_128_even_with_worse_tags():
    assert quality_key(MP3_320, BARE) > quality_key(MP3_128, RICH)


def test_tags_break_tie():
    assert quality_key(MP3_320, RICH) > quality_key(MP3_320, BARE)


def test_completeness_counts_cover():
    assert completeness(BARE, has_cover=True) == completeness(BARE) + 1


def test_labels():
    assert label(FLAC24) == "FLAC 24-bit/96 kHz" and label(MP3_320) == "MP3 320 kbps"
    assert label(FLAC16) == "FLAC 16-bit/44.1 kHz"


def test_reason_strings():
    assert winner_reason((FLAC16, BARE, False), (MP3_320, RICH, False)) == "FLAC beats MP3 320 kbps"
    assert winner_reason((FLAC24, BARE, False), (FLAC16, BARE, False)) == "24-bit/96 kHz beats 16-bit/44.1 kHz"
    assert winner_reason((MP3_320, BARE, False), (MP3_128, BARE, False)) == "320 kbps beats 128 kbps"
    assert winner_reason((MP3_320, RICH, False), (MP3_320, BARE, False)) == "More complete tags (9 vs 1)"


def rec(i, title="Song", artist="A", album="Al", duration=200.0, mbid=None, root="incoming", **extra):
    return {"id": i, "root": root, "status": "new", "acoustid_id": extra.pop("acoustid_id", None),
            "info": {"duration": duration}, "tags": {"title": title, "artist": artist, "album": album,
                                                     "mb_recording_id": mbid, **extra}}


def _ids(groups):
    return sorted(sorted(r["id"] for r in g) for g in groups)


def test_same_recording_far_duration_not_dup():
    assert find_duplicates([rec(1, mbid="m", duration=210)], [rec(2, mbid="m", duration=250)]) == []


def test_same_recording_close_duration_dup():
    assert _ids(find_duplicates([rec(1, mbid="m", duration=200)], [rec(2, mbid="m", duration=202.5)])) == [[1, 2]]


def test_different_recording_ids_not_dup_even_if_tags_match():
    assert find_duplicates([rec(1, mbid="m1")], [rec(2, mbid="m2")]) == []


def test_fallback_normalised_match():
    assert normalise("Song (feat. X)") == normalise("song") == "song"
    assert _ids(find_duplicates([rec(1, title="Song (feat. X)")], [rec(2, title="song!")])) == [[1, 2]]


def test_acoustid_match():
    assert _ids(find_duplicates([rec(1, title="x", acoustid_id="a")], [rec(2, title="y", acoustid_id="a")])) == \
        [[1, 2]]


def test_groups_merge_transitively_and_skip_missing():
    a, b, c = rec(1), rec(2), rec(3)
    gone = rec(4) | {"status": "missing"}
    assert _ids(find_duplicates([a, b], [a, b, c, gone])) == [[1, 2, 3]]


def test_incomplete_tags_never_fallback_match():
    assert find_duplicates([rec(1, album=None)], [rec(2, album=None)]) == []


def test_merge_fills_only_empty():
    w = TagFields(title="T", genre=None, date=None)
    l1 = TagFields(title="Other", genre="Rock")
    l2 = TagFields(genre="Pop", date="1999")
    assert merge_fields(w, [l1, l2]) == {"genre": "Rock", "date": "1999"}
