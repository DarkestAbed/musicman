import os

import pytest
from musicman_common.errors import AppError


def test_resolve_inside_ok(roots):
    p = roots.resolve("incoming", "a/b.mp3")
    assert p == roots.path("incoming") / "a" / "b.mp3"


def test_resolve_root_itself(roots):
    assert roots.resolve("music", "") == roots.path("music")


def test_dotdot_rejected(roots):
    with pytest.raises(AppError) as e:
        roots.resolve("incoming", "../etc/passwd")
    assert e.value.kind == "path_outside_roots" and e.value.status == 400


def test_absolute_rejected(roots):
    with pytest.raises(AppError) as e:
        roots.resolve("incoming", "/etc/passwd")
    assert e.value.kind == "path_outside_roots"


def test_symlink_escape_rejected(roots, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, roots.path("incoming") / "link")
    with pytest.raises(AppError) as e:
        roots.resolve("incoming", "link/x.mp3")
    assert e.value.kind == "path_outside_roots"


def test_unknown_root_rejected(roots):
    with pytest.raises(AppError) as e:
        roots.resolve("nope", "a")
    assert e.value.kind == "unknown_root"


def test_targets_listed(roots):
    (roots.settings.targets_dir / "usb").mkdir()
    (roots.settings.targets_dir / "backup").mkdir()
    names = roots.names()
    assert {"incoming", "music", "removed", "media", "target:usb", "target:backup"} <= set(names)
    assert roots.resolve("target:usb", "x") == roots.settings.targets_dir / "usb" / "x"


def test_relative_roundtrip(roots):
    p = roots.resolve("music", "AA/Al/01 - T.flac")
    assert roots.relative(p) == ("music", "AA/Al/01 - T.flac")


def test_same_mount(roots):
    assert roots.same_mount("music", "music") and not roots.same_mount("incoming", "music")
