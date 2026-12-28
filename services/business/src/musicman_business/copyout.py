"""Copy library music to a drive or copy target: destinations, selection, plan.

musicman knows nothing about devices: the owner picks the destination folder, and files land there in
the library layout. Nothing on a destination is ever deleted or overwritten.
"""
import os
from pathlib import Path

from musicman_common.errors import AppError

from .paths import Roots


def is_copy_root(root: str) -> bool:
    return root == "media" or root.startswith("target:")


def on_a_drive(folder: Path, media_root: Path) -> bool:
    """True when folder sits on another filesystem than the media root, i.e. on a mounted drive."""
    return folder.stat().st_dev != media_root.stat().st_dev


def destination(roots: Roots, root: str, path: str) -> Path:
    """The folder to copy into, after every check: copy root, exists, on a drive (media), writable."""
    if not is_copy_root(root):
        raise AppError("not_a_copy_destination", "Music can only be copied to removable media or a copy target",
                       400, {"root": root})
    folder = roots.resolve(root, path)
    if not folder.is_dir():
        raise AppError("not_found", "That folder doesn't exist", 404, {"root": root, "path": path})
    if root == "media" and not on_a_drive(folder, roots.path("media")):
        raise AppError("not_on_a_drive", "That folder isn't on a plugged-in drive. Open the drive's folder "
                       "(nothing is copied onto the server's own disk).", 400, {"root": root, "path": path})
    if not os.access(folder, os.W_OK):
        raise AppError("not_writable", "musicman can't write to that folder", 403, {"root": root, "path": path})
    return folder
