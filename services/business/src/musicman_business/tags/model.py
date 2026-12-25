"""One set of tag fields and audio properties, whatever the file format."""
from pydantic import BaseModel


class TagFields(BaseModel):
    title: str | None = None
    artist: str | None = None
    album_artist: str | None = None
    album: str | None = None
    track_no: int | None = None
    track_total: int | None = None
    disc_no: int | None = None
    disc_total: int | None = None
    date: str | None = None
    genre: str | None = None
    composer: str | None = None
    comment: str | None = None
    artists: list[str] = []  # only filled when the file holds several artist values
    compilation: bool = False
    mb_recording_id: str | None = None
    mb_release_id: str | None = None
    mb_release_group_id: str | None = None
    mb_artist_id: str | None = None
    mb_album_artist_id: str | None = None


TEXT_FIELDS = ("title", "artist", "album_artist", "album", "date", "genre", "composer", "comment",
               "mb_recording_id", "mb_release_id", "mb_release_group_id", "mb_artist_id", "mb_album_artist_id")


class AudioInfo(BaseModel):
    format: str
    codec: str
    lossless: bool
    bitrate: int | None = None
    sample_rate: int = 0
    bit_depth: int | None = None
    duration: float = 0.0
    has_cover: bool = False
