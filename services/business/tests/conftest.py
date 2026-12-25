import pytest
from musicman_business.config import Settings
from musicman_business.paths import Roots


@pytest.fixture
def roots(tmp_path):
    for d in ("incoming", "music", "removed", "media", "targets"):
        (tmp_path / d).mkdir()
    s = Settings(incoming_dir=tmp_path / "incoming", music_dir=tmp_path / "music",
                 removed_dir=tmp_path / "removed", media_dir=tmp_path / "media",
                 targets_dir=tmp_path / "targets", mb_contact="test@example.invalid")
    return Roots(s)
