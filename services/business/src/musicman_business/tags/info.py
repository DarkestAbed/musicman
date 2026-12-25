"""Technical properties of an audio file."""
from pathlib import Path

from .io import _open, read_cover
from .model import AudioInfo

LOSSLESS_CODECS = {"flac", "alac", "pcm", "wavpack", "ape"}


def _codec(f, path: Path) -> str:
    name = type(f).__name__
    if name in ("MP3", "EasyMP3"):
        return "mp3"
    if name in ("MP4", "EasyMP4"):
        c = getattr(f.info, "codec", "") or ""
        return "alac" if c.startswith("alac") else "aac"
    if name == "FLAC":
        return "flac"
    if name == "OggVorbis":
        return "vorbis"
    if name == "OggOpus":
        return "opus"
    if name in ("WAVE", "AIFF"):
        return "pcm"
    if name == "ASF":
        return "wma"
    if name == "WavPack":
        return "wavpack"
    if name == "MonkeysAudio":
        return "ape"
    return path.suffix.lower().lstrip(".")


def read_info(path: Path) -> AudioInfo:
    f = _open(path)
    i = f.info
    codec = _codec(f, path)
    lossless = codec in LOSSLESS_CODECS
    depth = getattr(i, "bits_per_sample", None) or getattr(i, "bits_per_raw_sample", None)
    bitrate = getattr(i, "bitrate", None) or None
    try:
        has_cover = read_cover(path) is not None
    except Exception:  # noqa: BLE001 - a broken picture block shouldn't hide the file
        has_cover = False
    return AudioInfo(
        format=path.suffix.lower().lstrip("."), codec=codec, lossless=lossless, bitrate=bitrate,
        sample_rate=int(getattr(i, "sample_rate", 0) or 0), bit_depth=int(depth) if lossless and depth else None,
        duration=float(getattr(i, "length", 0.0) or 0.0), has_cover=has_cover)
