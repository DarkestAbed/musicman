"""Which copy is best: lossless > lossy; lossless by bit depth then sample rate; lossy by bitrate; then tags."""
from .tags.model import AudioInfo, TagFields

COUNTED = ("title", "artist", "album_artist", "album", "track_no", "track_total", "disc_no", "date", "genre",
           "composer", "mb_recording_id", "mb_release_id")
CODEC_LABEL = {"mp3": "MP3", "aac": "AAC", "alac": "ALAC", "flac": "FLAC", "vorbis": "Ogg Vorbis",
               "opus": "Opus", "pcm": "WAV", "wma": "WMA", "wavpack": "WavPack", "ape": "APE"}


def completeness(t: TagFields, has_cover: bool = False) -> int:
    return sum(1 for f in COUNTED if getattr(t, f) not in (None, "")) + int(has_cover)


def quality_key(info: AudioInfo, tags: TagFields, has_cover: bool = False) -> tuple:
    if info.lossless:
        return (1, info.bit_depth or 16, info.sample_rate, 0, completeness(tags, has_cover))
    return (0, 0, 0, info.bitrate or 0, completeness(tags, has_cover))


def codec_label(info: AudioInfo) -> str:
    return CODEC_LABEL.get(info.codec, info.codec.upper())


def _resolution(info: AudioInfo) -> str:
    return f"{info.bit_depth or 16}-bit/{info.sample_rate / 1000:g} kHz"


def _kbps(info: AudioInfo) -> str:
    return f"{round((info.bitrate or 0) / 1000)} kbps"


def label(info: AudioInfo) -> str:
    return f"{codec_label(info)} {_resolution(info) if info.lossless else _kbps(info)}"


Candidate = tuple[AudioInfo, TagFields, bool]  # info, tags, has_cover


def winner_reason(w: Candidate, lo: Candidate) -> str:
    wi, li = w[0], lo[0]
    if wi.lossless and not li.lossless:
        return f"{codec_label(wi)} beats {label(li)}"
    if wi.lossless and li.lossless and _resolution(wi) != _resolution(li):
        return f"{_resolution(wi)} beats {_resolution(li)}"
    if not wi.lossless and not li.lossless and _kbps(wi) != _kbps(li):
        return f"{_kbps(wi)} beats {_kbps(li)}"
    return f"More complete tags ({completeness(w[1], w[2])} vs {completeness(lo[1], lo[2])})"
