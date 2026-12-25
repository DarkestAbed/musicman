"""Business settings, from environment variables."""
from pathlib import Path

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    incoming_dir: Path = Path("/srv/incoming")
    music_dir: Path = Path("/srv/music")
    removed_dir: Path = Path("/srv/removed")
    media_dir: Path = Path("/srv/media")
    targets_dir: Path = Path("/srv/targets")
    data_url: str = "http://data:8000"
    acoustid_key: str | None = None
    mb_contact: str = "unset"
    log_level: str = "INFO"
