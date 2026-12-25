import pytest
from musicman_business.layout import detect_compilations, library_rel_path, missing_required, sanitize
from musicman_business.tags.model import TagFields as T
from musicman_common.errors import AppError


def test_basic_path():
    assert library_rel_path(T(album_artist="AA", album="Al", track_no=3, title="T"), ".flac") == "AA/Al/03 - T.flac"


def test_fallback_artist():
    assert library_rel_path(T(artist="A", album="Al", track_no=1, title="T"), ".mp3") == "A/Al/01 - T.mp3"


def test_multidisc():
    t = T(album_artist="AA", album="Al", track_no=5, title="T", disc_no=2, disc_total=2)
    assert library_rel_path(t, ".mp3") == "AA/Al/2-05 - T.mp3"


def test_single_disc_total_one_has_no_prefix():
    t = T(album_artist="AA", album="Al", track_no=5, title="T", disc_no=1, disc_total=1)
    assert library_rel_path(t, ".mp3") == "AA/Al/05 - T.mp3"


def test_three_digit_tracks():
    t = T(album_artist="AA", album="Al", track_no=7, track_total=120, title="T")
    assert library_rel_path(t, ".mp3") == "AA/Al/007 - T.mp3"


def test_compilation():
    t = T(artist="X", album="Hits", track_no=1, title="T", compilation=True)
    assert library_rel_path(t, ".mp3") == "Various Artists/Hits/01 - T.mp3"


def test_album_artist_beats_compilation_flag():
    t = T(artist="X", album_artist="DJ", album="Mix", track_no=1, title="T", compilation=True)
    assert library_rel_path(t, ".mp3").startswith("DJ/")


def test_extension_lowercased():
    assert library_rel_path(T(artist="A", album="Al", track_no=1, title="T"), ".FLAC").endswith(".flac")


def test_sanitize_illegal_and_dots():
    assert sanitize('AC/DC: "Live"...') == "AC_DC_ _Live_"


def test_sanitize_empty_and_control():
    assert sanitize("  \x00 ") == "_" and sanitize("..") == "_"


def test_long_unicode_truncated():
    s = sanitize("ü" * 300)
    assert len(s.encode()) <= 200 and s.encode().decode() == s and s


def test_long_title_keeps_extension():
    p = library_rel_path(T(artist="A", album="Al", track_no=1, title="x" * 400), ".flac")
    name = p.split("/")[-1]
    assert name.endswith(".flac") and len(name.encode()) <= 255


def test_missing_tags_listed():
    with pytest.raises(AppError) as e:
        library_rel_path(T(title="T"), ".mp3")
    assert e.value.kind == "missing_tags" and e.value.status == 422
    assert e.value.detail["missing"] == ["album_artist_or_artist", "album", "track_no"]


def test_missing_required_ok():
    assert missing_required(T(title="T", artist="A", album="Al", track_no=1)) == []


def test_detect_compilations():
    recs = [{"id": i, "tags": {"album": "Hits", "artist": a}} for i, a in enumerate(["X", "Y", "Z"])]
    recs.append({"id": 9, "tags": {"album": "Solo", "artist": "Q"}})
    recs.append({"id": 10, "tags": {"album": "Hits2", "artist": "X", "album_artist": "X"}})
    assert detect_compilations(recs) == {0, 1, 2}


def test_leading_dots_never_make_hidden_folders():
    p = library_rel_path(T(album_artist="Metallica", album="...And Justice for All", title=".Intro", track_no=1),
                         ".mp3")
    assert p == "Metallica/And Justice for All/01 - .Intro.mp3"  # the file name starts with the number
    assert sanitize("...") == "_"


def test_compilations_are_detected_per_folder():
    def r(i, folder, artist):
        return {"id": i, "rel_path": f"{folder}/{i}.mp3", "tags": {"album": "Greatest Hits", "artist": artist}}
    assert detect_compilations([r(1, "x", "Queen"), r(2, "y", "ABBA")]) == set()
    assert detect_compilations([r(1, "x", "Queen"), r(2, "x", "ABBA")]) == {1, 2}
