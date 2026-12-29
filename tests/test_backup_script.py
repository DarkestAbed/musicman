"""scripts/backup-sample.sh: a copy of some albums and all of incoming, before the first real tag writes."""
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).parent.parent / "scripts" / "backup-sample.sh"


def test_backup_copies_a_sample_of_albums_and_all_of_incoming(tmp_path):
    music, incoming, dest = tmp_path / "Music", tmp_path / "incoming", tmp_path / "backup"
    for i in range(5):
        (music / f"Artist {i}" / "Album").mkdir(parents=True)
        (music / f"Artist {i}" / "Album" / "01 - T.mp3").write_bytes(b"m" * 10)
    (incoming / "new").mkdir(parents=True)
    (incoming / "new" / "a.flac").write_bytes(b"i")
    env = {**os.environ, "MUSIC_DIR": str(music), "INCOMING_DIR": str(incoming)}
    r = subprocess.run(["bash", str(SCRIPT), str(dest), "2"], env=env, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    run = next(dest.iterdir())
    assert len(list((run / "Music").glob("*/*/01 - T.mp3"))) == 2
    assert (run / "incoming" / "new" / "a.flac").read_bytes() == b"i"
    assert all((music / f"Artist {i}" / "Album" / "01 - T.mp3").exists() for i in range(5))   # only read


def test_backup_refuses_a_destination_inside_the_music_folders(tmp_path):
    music, incoming = tmp_path / "Music", tmp_path / "incoming"
    music.mkdir()
    incoming.mkdir()
    env = {**os.environ, "MUSIC_DIR": str(music), "INCOMING_DIR": str(incoming)}
    r = subprocess.run(["bash", str(SCRIPT), str(music / "bk")], env=env, capture_output=True, text=True, check=False)
    assert r.returncode != 0 and not (music / "bk").exists()
