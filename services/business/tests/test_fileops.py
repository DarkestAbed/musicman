import errno
import os
import shutil

import pytest
from musicman_business import fileops
from musicman_common.errors import AppError


@pytest.fixture
def two(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    src = a / "song.mp3"
    src.write_bytes(b"audio" * 1000)
    return a, b, src


def _no_temps(*dirs):
    return not any(p.name.endswith(fileops.TMP_SUFFIX) for d in dirs for p in d.rglob("*"))


def test_same_mount_rename(two):
    a, _, src = two
    dst = fileops.move(src, a / "sub" / "x.mp3", same_mount=True)
    assert dst.read_bytes() == b"audio" * 1000 and not src.exists()


def test_cross_mount_copy_verify_remove(two):
    _, b, src = two
    dst = fileops.move(src, b / "deep" / "x.mp3", same_mount=False)
    assert dst.read_bytes() == b"audio" * 1000 and not src.exists() and _no_temps(b)


def test_existing_target_refused(two):
    _a, b, src = two
    (b / "x.mp3").write_bytes(b"other")
    with pytest.raises(AppError) as e:
        fileops.move(src, b / "x.mp3", same_mount=False)
    assert e.value.kind == "target_exists" and e.value.status == 409
    assert src.exists() and (b / "x.mp3").read_bytes() == b"other"


def test_disk_full_leaves_source_and_no_temp(two, monkeypatch):
    _a, b, src = two

    def full(*args, **kw):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(shutil, "copyfileobj", full)
    with pytest.raises(AppError) as e:
        fileops.move(src, b / "x.mp3", same_mount=False)
    assert e.value.kind == "move_failed" and "No space" in e.value.message
    assert src.read_bytes() == b"audio" * 1000 and not (b / "x.mp3").exists() and _no_temps(b)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_permission_denied_dst(two):
    _a, b, src = two
    b.chmod(0o500)
    try:
        with pytest.raises(AppError) as e:
            fileops.move(src, b / "x.mp3", same_mount=False)
        assert e.value.kind == "move_failed"
        assert src.exists()
    finally:
        b.chmod(0o700)


def test_hash_mismatch_aborts(two, monkeypatch):
    _a, b, src = two
    real = fileops.file_hash
    monkeypatch.setattr(fileops, "file_hash", lambda p: "bad" if p.name.endswith(fileops.TMP_SUFFIX) else real(p))
    with pytest.raises(AppError) as e:
        fileops.move(src, b / "x.mp3", same_mount=False)
    assert e.value.kind == "move_failed" and src.exists() and _no_temps(b) and not (b / "x.mp3").exists()


def test_source_vanished_is_file_missing(two):
    _a, b, src = two
    src.unlink()
    with pytest.raises(AppError) as e:
        fileops.move(src, b / "x.mp3", same_mount=False)
    assert e.value.kind == "file_missing"


def test_sidecar_moves_with_track(two):
    a, b, src = two
    (a / "song.lrc").write_text("lyrics")
    (a / "song.cue").write_text("cue")
    fileops.move(src, b / "Track.mp3", same_mount=False)
    assert (b / "Track.lrc").read_text() == "lyrics" and (b / "Track.cue").exists()
    assert not (a / "song.lrc").exists()


def test_cover_jpg_stays(two):
    a, b, src = two
    (a / "cover.jpg").write_bytes(b"img")
    fileops.move(src, b / "x.mp3", same_mount=False)
    assert (a / "cover.jpg").exists()


def test_copy_keeps_source(two):
    _a, b, src = two
    dst = fileops.copy(src, b / "x.mp3")
    assert src.exists() and dst.read_bytes() == src.read_bytes()


def test_copy_directory(two):
    a, b, src = two
    (a / "inner").mkdir()
    (a / "inner" / "t.flac").write_bytes(b"f")
    fileops.copy(a, b / "a-copy")
    assert (b / "a-copy" / "song.mp3").exists() and (b / "a-copy" / "inner" / "t.flac").exists()
    assert src.exists()


def test_prune_empty_dirs_keeps_nonempty(tmp_path):
    root = tmp_path / "root"
    (root / "A" / "B" / "C").mkdir(parents=True)
    (root / "A" / "keep.txt").write_text("x")
    fileops.prune_empty_dirs(root / "A" / "B" / "C", root)
    assert not (root / "A" / "B").exists() and (root / "A").exists() and root.exists()


def test_prune_never_removes_stop(tmp_path):
    root = tmp_path / "root"
    (root / "A").mkdir(parents=True)
    fileops.prune_empty_dirs(root / "A", root)
    assert root.exists() and not (root / "A").exists()


def test_removed_destination_suffixes(roots):
    base = roots.path("removed") / "incoming" / "x"
    base.mkdir(parents=True)
    (base / "a.mp3").write_bytes(b"1")
    (base / "a (1).mp3").write_bytes(b"1")
    assert fileops.removed_destination(roots, "incoming", "x/a.mp3") == base / "a (2).mp3"
    assert fileops.removed_destination(roots, "music", "AA/b.flac") == roots.path("removed") / "music" / "AA" / "b.flac"


def test_cross_mount_move_of_a_250_byte_name(two):
    _, b, src = two
    long = "x" * 246 + ".mp3"
    dst = fileops.move(src, b / long, same_mount=False)
    assert dst.is_file() and not src.exists() and _no_temps(b)


def test_sidecar_failure_after_track_moved_is_not_an_error(two, monkeypatch):
    _, b, src = two
    lrc = src.with_suffix(".lrc")
    lrc.write_text("[00:01]la")
    real = fileops._move_one

    def flaky(s, d, same_mount):
        if s.suffix == ".lrc":
            raise AppError("move_failed", "boom", 500)
        return real(s, d, same_mount)
    monkeypatch.setattr(fileops, "_move_one", flaky)
    dst = fileops.move(src, b / "x.mp3", same_mount=False)
    assert dst.is_file() and not src.exists() and lrc.exists()


def test_cross_mount_copy_flushes_the_destination_folder(two, fsynced):
    _, b, src = two
    dst = fileops.copy(src, b / "x.mp3")
    assert dst.stat().st_ino in fsynced and b.stat().st_ino in fsynced
