"""Make writes survive a power cut: flush a file's bytes, then the folder entry that names it."""
import logging
import os
from pathlib import Path

log = logging.getLogger("musicman.durable")


def fsync_file(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def fsync_dir(path: Path) -> None:
    """Flush a folder so a rename or new file inside it is on disk (ignored where folders can't be opened)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError as exc:   # some filesystems refuse to flush a folder; the file itself is already written
        log.warning("couldn't flush folder %s: %s", path, exc)
    finally:
        os.close(fd)


def replace_durably(tmp: Path, dst: Path) -> None:
    """os.replace(tmp, dst), with tmp's bytes on disk before the rename and the rename on disk after."""
    fsync_file(tmp)
    os.replace(tmp, dst)
    fsync_dir(dst.parent)
