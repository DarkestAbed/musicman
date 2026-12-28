import base64
import os

import pytest
from musicman_business.tags.info import read_info
from musicman_business.tags.io import UnsupportedFormat, read_cover, read_tags, write_tags
from musicman_business.tags.model import TagFields
from musicman_common.errors import AppError
from mutagen.id3 import ID3, TPE1, TRCK

PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")

FULL = {"title": "Tïtle", "artist": "A", "album_artist": "AA", "album": "Al", "track_no": 3, "track_total": 12,
            "disc_no": 1, "disc_total": 2, "date": "1999", "genre": "Rock", "composer": "C", "comment": "c",
            "mb_recording_id": "11111111-1111-1111-1111-111111111111",
            "mb_release_id": "22222222-2222-2222-2222-222222222222"}


@pytest.mark.parametrize("name", ["x.mp3", "x.m4a", "x.flac", "x.ogg", "x.opus", "x.wav", "x.wma"])
def test_roundtrip_all_fields(audio_samples, name):
    p = audio_samples(name)
    f = TagFields(**FULL)
    write_tags(p, f, cover=PNG_1PX)
    assert read_tags(p) == f
    assert read_cover(p) == PNG_1PX
    assert read_info(p).has_cover


@pytest.mark.parametrize("name", ["x.mp3", "x.m4a", "x.flac", "x.ogg"])
def test_compilation_and_multi_artist_roundtrip(audio_samples, name):
    p = audio_samples(name)
    f = TagFields(title="T", artist="X; Y", artists=["X", "Y"], compilation=True)
    write_tags(p, f)
    assert read_tags(p) == f


def test_clearing_a_field_removes_it(audio_samples):
    p = audio_samples("x.flac")
    write_tags(p, TagFields(**FULL))
    write_tags(p, TagFields(**{**FULL, "genre": None}))
    assert read_tags(p).genre is None


def test_write_keeps_cover_when_none_given(audio_samples):
    p = audio_samples("x.mp3")
    write_tags(p, TagFields(title="a"), cover=PNG_1PX)
    write_tags(p, TagFields(title="b"))
    assert read_cover(p) == PNG_1PX


def test_info_lossless_flags(audio_samples):
    assert read_info(audio_samples("x.flac")).lossless
    hi = read_info(audio_samples("x24.flac"))
    assert hi.bit_depth == 24 and hi.sample_rate == 96000
    i = read_info(audio_samples("x.mp3"))
    assert not i.lossless and 300_000 <= i.bitrate <= 330_000 and i.codec == "mp3"
    assert 1.9 <= i.duration <= 2.2
    assert read_info(audio_samples("x.m4a")).codec == "aac"
    assert read_info(audio_samples("x.wav")).lossless


def test_track_slash_parsing(audio_samples):
    p = audio_samples("x.mp3")
    t = ID3()
    t.add(TRCK(encoding=3, text=["3/12"]))
    t.save(p)
    r = read_tags(p)
    assert (r.track_no, r.track_total) == (3, 12)


def test_id3_latin1_multivalue_read_and_utf8_write(audio_samples):
    p = audio_samples("x.mp3")
    t = ID3()
    t.add(TPE1(encoding=0, text=["Björk", "Thom"]))
    t.save(p, v2_version=4)
    r = read_tags(p)
    assert r.artists == ["Björk", "Thom"] and r.artist == "Björk; Thom"
    write_tags(p, r.model_copy(update={"artist": "Björk; Thom; X", "artists": []}))
    assert ID3(p)["TPE1"].encoding == 3 and list(ID3(p)["TPE1"].text) == ["Björk", "Thom", "X"]


def test_id3v23_latin1_read(audio_samples):
    p = audio_samples("x.mp3")
    t = ID3()
    t.add(TPE1(encoding=0, text=["Björk"]))
    t.save(p, v2_version=3)
    assert read_tags(p).artist == "Björk"


def test_garbage_track_number_ignored(audio_samples):
    p = audio_samples("x.mp3")
    t = ID3()
    t.add(TRCK(encoding=3, text=["A side"]))
    t.save(p)
    assert read_tags(p).track_no is None


def test_write_failure_leaves_original(audio_samples, monkeypatch):
    p = audio_samples("x.mp3")
    before = p.read_bytes()

    def boom(*a, **k):
        raise OSError("disk on fire")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        write_tags(p, TagFields(title="x"))
    assert p.read_bytes() == before
    assert not list(p.parent.glob(".*musicman-tmp"))


def test_unsupported_raises(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    with pytest.raises(UnsupportedFormat) as e:
        read_tags(tmp_path / "a.txt")
    assert e.value.kind == "unsupported_format"


def test_corrupt_audio_raises_unreadable(tmp_path):
    (tmp_path / "bad.mp3").write_bytes(b"\x00garbage" * 10)
    from musicman_common.errors import AppError
    with pytest.raises(AppError) as e:
        read_info(tmp_path / "bad.mp3")
    assert e.value.kind == "unreadable"


def _set_raw_genres(p, values):
    import mutagen
    from mutagen.id3 import TCON
    f = mutagen.File(p)
    if f.tags is None:
        f.add_tags()
    if p.suffix == ".mp3":
        f.tags.add(TCON(encoding=3, text=values))
    elif p.suffix == ".m4a":
        f.tags["\xa9gen"] = values
    else:
        f.tags["GENRE"] = values
    f.save()


def _raw_genres(p):
    import mutagen
    f = mutagen.File(p)
    if p.suffix == ".mp3":
        return [str(x) for x in f.tags["TCON"].text]
    if p.suffix == ".m4a":
        return list(f.tags["\xa9gen"])
    return list(f.tags["GENRE"])


@pytest.mark.parametrize("name", ["x.mp3", "x.m4a", "x.flac", "x.ogg"])
def test_unchanged_multivalue_field_survives_edit(audio_samples, name):
    p = audio_samples(name)
    _set_raw_genres(p, ["Rock", "Indie"])
    write_tags(p, read_tags(p).model_copy(update={"title": "New title"}))
    assert _raw_genres(p) == ["Rock", "Indie"]
    assert read_tags(p).title == "New title"


def test_other_comment_frames_survive_edit(audio_samples):
    from mutagen.id3 import COMM
    p = audio_samples("x.mp3")
    write_tags(p, TagFields(title="a", comment="main"))
    tags = ID3(p)
    tags.add(COMM(encoding=3, lang="eng", desc="iTunNORM", text=["0000 1111"]))
    tags.save(p)
    write_tags(p, read_tags(p).model_copy(update={"comment": "changed"}))
    descs = {c.desc: str(c.text[0]) for c in ID3(p).getall("COMM")}
    assert descs == {"": "changed", "iTunNORM": "0000 1111"}


@pytest.mark.parametrize("name", ["x.mp3", "x.flac"])
def test_artist_edit_replaces_multi_artist_values(audio_samples, name):
    p = audio_samples(name)
    write_tags(p, TagFields(title="T", artist="A; B", artists=["A", "B"]))
    write_tags(p, read_tags(p).model_copy(update={"artist": "NEW"}))
    t = read_tags(p)
    assert t.artist == "NEW" and t.artists == []


def test_write_tags_on_a_250_byte_name(audio_samples):
    p = audio_samples("x.mp3", as_name="t" * 246 + ".mp3")
    write_tags(p, TagFields(title="long"))
    assert read_tags(p).title == "long"


def test_write_tags_reaches_disk_before_returning(audio_samples, fsynced):
    # without fsync, a power cut right after a save can leave an empty file where the original was
    p = audio_samples("x.flac")
    write_tags(p, TagFields(title="durable"))
    assert p.stat().st_ino in fsynced            # the new contents
    assert p.parent.stat().st_ino in fsynced     # the rename that put them in place


def test_raw_aac_says_it_cannot_hold_tags_and_is_left_untouched(audio_samples):
    p = audio_samples("x.aac")
    before = p.read_bytes()
    with pytest.raises(AppError) as e:
        write_tags(p, TagFields(title="x"))
    assert e.value.kind == "untaggable" and ".m4a" in e.value.message
    assert p.read_bytes() == before and not list(p.parent.glob(".*musicman-tmp"))
