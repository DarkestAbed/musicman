"""Path safety: every path musicman touches must stay inside a configured root."""
from pathlib import Path

from musicman_common.errors import AppError

from .config import Settings

FIXED_ROOTS = ("incoming", "music", "removed", "media")


class Roots:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._fixed = {
            "incoming": settings.incoming_dir, "music": settings.music_dir,
            "removed": settings.removed_dir, "media": settings.media_dir,
        }

    def path(self, root: str) -> Path:
        if root in self._fixed:
            return self._fixed[root]
        if root.startswith("target:"):
            name = root.removeprefix("target:")
            if name and "/" not in name and name not in (".", "..") and (self.settings.targets_dir / name).is_dir():
                return self.settings.targets_dir / name
        raise AppError("unknown_root", f"Unknown folder: {root}", 400)

    def names(self) -> list[str]:
        targets = []
        if self.settings.targets_dir.is_dir():
            targets = sorted(f"target:{p.name}" for p in self.settings.targets_dir.iterdir() if p.is_dir())
        return [*FIXED_ROOTS, *targets]

    def resolve(self, root: str, rel: str) -> Path:
        base = self.path(root)
        if Path(rel).is_absolute():
            raise AppError("path_outside_roots", "Absolute paths are not allowed", 400, {"path": rel})
        candidate = base / rel
        real_base = base.resolve()
        if not candidate.resolve().is_relative_to(real_base):
            raise AppError("path_outside_roots", "That path is outside musicman's folders", 400, {"path": rel})
        return Path(base, *Path(rel).parts) if rel else base

    def relative(self, path: Path) -> tuple[str, str]:
        real = path.resolve()
        for name in self.names():
            base = self.path(name).resolve()
            if real.is_relative_to(base):
                rel = real.relative_to(base).as_posix()
                return name, "" if rel == "." else rel
        raise AppError("path_outside_roots", "That path is outside musicman's folders", 400, {"path": str(path)})

    @staticmethod
    def same_mount(a: str, b: str) -> bool:
        return a == b
