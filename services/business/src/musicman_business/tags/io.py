"""Read and write tags with mutagen. Three families: ID3 (MP3/WAV/AIFF), MP4 atoms, Vorbis comments; plus ASF."""
import base64
import os
import shutil
from pathlib import Path

import mutagen
from musicman_common.errors import AppError
from mutagen._vorbis import VCommentDict
from mutagen.asf import ASF
from mutagen.flac import FLAC, Picture
from mutagen.id3 import (
    APIC,
    COMM,
    ID3,
    TALB,
    TCMP,
    TCOM,
    TCON,
    TDRC,
    TIT2,
    TPE1,
    TPE2,
    TPOS,
    TRCK,
    TXXX,
    UFID,
    ID3NoHeaderError,
)
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis

from .model import TagFields

AUDIO_EXTS = {".mp3", ".m4a", ".mp4", ".aac", ".flac", ".ogg", ".oga", ".opus", ".wav", ".aiff", ".aif", ".wma"}
TMP_SUFFIX = ".musicman-tmp"
MB_UFID_OWNER = "http://musicbrainz.org"
SEP = "; "


class UnsupportedFormat(AppError):
    def __init__(self, path: Path):
        super().__init__("unsupported_format", f"Not a supported audio file: {path.name}", 415, {"path": str(path)})


def _open(path: Path):
    if path.suffix.lower() not in AUDIO_EXTS:
        raise UnsupportedFormat(path)
    try:
        f = mutagen.File(path)
    except Exception as exc:
        raise AppError("unreadable", f"Couldn't read {path.name}: {exc}", 422, {"path": str(path)}) from exc
    if f is None:
        raise AppError("unreadable", f"Couldn't read {path.name}: unknown audio data", 422, {"path": str(path)})
    return f


def family(f) -> str:
    if isinstance(f, MP4):
        return "mp4"
    if isinstance(f, ASF):
        return "asf"
    if isinstance(f.tags, VCommentDict) or isinstance(f, (FLAC, OggVorbis, OggOpus)):
        return "vorbis"
    return "id3"


def parse_pair(value) -> tuple[int | None, int | None]:
    if value is None:
        return None, None
    text = str(value).strip()
    a, _, b = text.partition("/")
    return _int(a), _int(b)


def _int(v) -> int | None:
    try:
        n = int(str(v).strip())
        return n if n >= 0 else None
    except (TypeError, ValueError):
        return None


def _first(values) -> str | None:
    if not values:
        return None
    v = str(values[0]).strip()
    return v or None


def _artist(values: list[str], t: dict) -> None:
    vals = [str(v).strip() for v in values if str(v).strip()]
    if len(vals) > 1:
        t["artists"] = vals
        t["artist"] = SEP.join(vals)
    elif vals:
        t["artist"] = vals[0]


# ---------------- ID3 ----------------
_ID3_TEXT = {"title": TIT2, "album_artist": TPE2, "album": TALB, "date": TDRC, "genre": TCON, "composer": TCOM}
_TXXX = {"mb_release_id": "MusicBrainz Album Id", "mb_release_group_id": "MusicBrainz Release Group Id",
         "mb_artist_id": "MusicBrainz Artist Id", "mb_album_artist_id": "MusicBrainz Album Artist Id"}


def _read_id3(tags) -> dict:
    t: dict = {}
    if tags is None:
        return t
    for field, cls in _ID3_TEXT.items():
        frame = tags.get(cls.__name__)
        if frame is not None:
            t[field] = _first([str(x) for x in frame.text])
    if "TPE1" in tags:
        _artist([str(x) for x in tags["TPE1"].text], t)
    t["track_no"], t["track_total"] = parse_pair(_first(tags["TRCK"].text) if "TRCK" in tags else None)
    t["disc_no"], t["disc_total"] = parse_pair(_first(tags["TPOS"].text) if "TPOS" in tags else None)
    comms = tags.getall("COMM")
    if comms:
        t["comment"] = _first([str(x) for x in comms[0].text])
    if "TCMP" in tags:
        t["compilation"] = _first(tags["TCMP"].text) == "1"
    for frame in tags.getall("UFID"):
        if frame.owner == MB_UFID_OWNER:
            t["mb_recording_id"] = frame.data.decode("ascii", "replace")
    for field, desc in _TXXX.items():
        frame = tags.get(f"TXXX:{desc}")
        if frame is not None:
            t[field] = _first(frame.text)
    return t


def _write_id3(tags, f: TagFields, cover: bytes | None) -> None:
    for cls in (*_ID3_TEXT.values(), TPE1, TRCK, TPOS, TCMP):
        tags.delall(cls.__name__)
    tags.delall("COMM")
    tags.delall(f"UFID:{MB_UFID_OWNER}")
    for desc in _TXXX.values():
        tags.delall(f"TXXX:{desc}")
    for field, cls in _ID3_TEXT.items():
        v = getattr(f, field)
        if v:
            tags.add(cls(encoding=3, text=[v]))
    artists = f.artists or ([f.artist] if f.artist else [])
    if artists:
        tags.add(TPE1(encoding=3, text=artists))
    if f.track_no is not None:
        tags.add(TRCK(encoding=3, text=[_pair(f.track_no, f.track_total)]))
    if f.disc_no is not None:
        tags.add(TPOS(encoding=3, text=[_pair(f.disc_no, f.disc_total)]))
    if f.comment:
        tags.add(COMM(encoding=3, lang="eng", desc="", text=[f.comment]))
    if f.compilation:
        tags.add(TCMP(encoding=3, text=["1"]))
    if f.mb_recording_id:
        tags.add(UFID(owner=MB_UFID_OWNER, data=f.mb_recording_id.encode("ascii")))
    for field, desc in _TXXX.items():
        v = getattr(f, field)
        if v:
            tags.add(TXXX(encoding=3, desc=desc, text=[v]))
    if cover is not None:
        tags.delall("APIC")
        tags.add(APIC(encoding=3, mime=_mime(cover), type=3, desc="Cover", data=cover))


def _pair(a, b) -> str:
    return f"{a}/{b}" if b else str(a)


# ---------------- MP4 ----------------
_MP4_TEXT = {"title": "\xa9nam", "album_artist": "aART", "album": "\xa9alb", "date": "\xa9day",
             "genre": "\xa9gen", "composer": "\xa9wrt", "comment": "\xa9cmt"}
_MP4_FREE = {"mb_recording_id": "MusicBrainz Track Id", **_TXXX}
_FREE_PREFIX = "----:com.apple.iTunes:"


def _read_mp4(tags) -> dict:
    t: dict = {}
    if tags is None:
        return t
    for field, key in _MP4_TEXT.items():
        if key in tags:
            t[field] = _first(tags[key])
    if "\xa9ART" in tags:
        _artist(tags["\xa9ART"], t)
    if tags.get("trkn"):
        n, total = tags["trkn"][0]
        t["track_no"], t["track_total"] = n or None, total or None
    if tags.get("disk"):
        n, total = tags["disk"][0]
        t["disc_no"], t["disc_total"] = n or None, total or None
    if "cpil" in tags:
        t["compilation"] = bool(tags["cpil"])
    for field, name in _MP4_FREE.items():
        key = _FREE_PREFIX + name
        if tags.get(key):
            t[field] = bytes(tags[key][0]).decode("utf-8", "replace").strip() or None
    return t


def _write_mp4(tags, f: TagFields, cover: bytes | None) -> None:
    for key in (*_MP4_TEXT.values(), "\xa9ART", "trkn", "disk", "cpil",
                *(_FREE_PREFIX + n for n in _MP4_FREE.values())):
        tags.pop(key, None)
    for field, key in _MP4_TEXT.items():
        v = getattr(f, field)
        if v:
            tags[key] = [v]
    artists = f.artists or ([f.artist] if f.artist else [])
    if artists:
        tags["\xa9ART"] = artists
    if f.track_no is not None:
        tags["trkn"] = [(f.track_no, f.track_total or 0)]
    if f.disc_no is not None:
        tags["disk"] = [(f.disc_no, f.disc_total or 0)]
    if f.compilation:
        tags["cpil"] = True
    for field, name in _MP4_FREE.items():
        v = getattr(f, field)
        if v:
            tags[_FREE_PREFIX + name] = [MP4FreeForm(v.encode("utf-8"))]
    if cover is not None:
        fmt = MP4Cover.FORMAT_PNG if _mime(cover) == "image/png" else MP4Cover.FORMAT_JPEG
        tags["covr"] = [MP4Cover(cover, imageformat=fmt)]


# ---------------- Vorbis comments (FLAC, Ogg Vorbis, Opus) ----------------
_VC_TEXT = {"title": "TITLE", "album_artist": "ALBUMARTIST", "album": "ALBUM", "date": "DATE",
            "genre": "GENRE", "composer": "COMPOSER", "comment": "COMMENT",
            "mb_recording_id": "MUSICBRAINZ_TRACKID", "mb_release_id": "MUSICBRAINZ_ALBUMID",
            "mb_release_group_id": "MUSICBRAINZ_RELEASEGROUPID", "mb_artist_id": "MUSICBRAINZ_ARTISTID",
            "mb_album_artist_id": "MUSICBRAINZ_ALBUMARTISTID"}
_VC_ALL = (*_VC_TEXT.values(), "ARTIST", "TRACKNUMBER", "TRACKTOTAL", "TOTALTRACKS", "DISCNUMBER", "DISCTOTAL",
           "TOTALDISCS", "COMPILATION", "ALBUM ARTIST")


def _read_vorbis(tags) -> dict:
    t: dict = {}
    if tags is None:
        return t
    get = lambda k: tags.get(k) or tags.get(k.lower())
    for field, key in _VC_TEXT.items():
        if get(key):
            t[field] = _first(get(key))
    if not t.get("album_artist") and get("ALBUM ARTIST"):
        t["album_artist"] = _first(get("ALBUM ARTIST"))
    if get("ARTIST"):
        _artist(get("ARTIST"), t)
    no, total = parse_pair(_first(get("TRACKNUMBER")))
    t["track_no"], t["track_total"] = no, total or _int(_first(get("TRACKTOTAL") or get("TOTALTRACKS")))
    no, total = parse_pair(_first(get("DISCNUMBER")))
    t["disc_no"], t["disc_total"] = no, total or _int(_first(get("DISCTOTAL") or get("TOTALDISCS")))
    if get("COMPILATION"):
        t["compilation"] = _first(get("COMPILATION")) == "1"
    return t


def _write_vorbis(f_obj, tags, f: TagFields, cover: bytes | None) -> None:
    for key in _VC_ALL:
        for k in (key, key.lower()):
            if k in tags:
                del tags[k]
    for field, key in _VC_TEXT.items():
        v = getattr(f, field)
        if v:
            tags[key] = [v]
    artists = f.artists or ([f.artist] if f.artist else [])
    if artists:
        tags["ARTIST"] = artists
    if f.track_no is not None:
        tags["TRACKNUMBER"] = [str(f.track_no)]
        if f.track_total:
            tags["TRACKTOTAL"] = [str(f.track_total)]
    if f.disc_no is not None:
        tags["DISCNUMBER"] = [str(f.disc_no)]
        if f.disc_total:
            tags["DISCTOTAL"] = [str(f.disc_total)]
    if f.compilation:
        tags["COMPILATION"] = ["1"]
    if cover is not None:
        pic = Picture()
        pic.type, pic.mime, pic.desc, pic.data = 3, _mime(cover), "Cover", cover
        if isinstance(f_obj, FLAC):
            f_obj.clear_pictures()
            f_obj.add_picture(pic)
        else:
            tags["METADATA_BLOCK_PICTURE"] = [base64.b64encode(pic.write()).decode("ascii")]


# ---------------- ASF (WMA) ----------------
_ASF_TEXT = {"title": "Title", "album_artist": "WM/AlbumArtist", "album": "WM/AlbumTitle", "date": "WM/Year",
             "genre": "WM/Genre", "composer": "WM/Composer", "comment": "Description",
             "mb_recording_id": "MusicBrainz/Track Id", "mb_release_id": "MusicBrainz/Album Id",
             "mb_release_group_id": "MusicBrainz/Release Group Id", "mb_artist_id": "MusicBrainz/Artist Id",
             "mb_album_artist_id": "MusicBrainz/Album Artist Id"}


def _asf_vals(tags, key) -> list[str]:
    return [str(v.value) for v in tags.get(key, [])]


def _read_asf(tags) -> dict:
    t: dict = {}
    for field, key in _ASF_TEXT.items():
        if key in tags:
            t[field] = _first(_asf_vals(tags, key))
    if "Author" in tags:
        _artist(_asf_vals(tags, "Author"), t)
    t["track_no"], t["track_total"] = parse_pair(_first(_asf_vals(tags, "WM/TrackNumber")))
    t["track_total"] = t["track_total"] or _int(_first(_asf_vals(tags, "TotalTracks")))
    t["disc_no"], t["disc_total"] = parse_pair(_first(_asf_vals(tags, "WM/PartOfSet")))
    if "WM/IsCompilation" in tags:
        t["compilation"] = _first(_asf_vals(tags, "WM/IsCompilation")) in ("1", "True", "true")
    return t


def _write_asf(tags, f: TagFields, cover: bytes | None) -> None:
    for key in (*_ASF_TEXT.values(), "Author", "WM/TrackNumber", "TotalTracks", "WM/PartOfSet", "WM/IsCompilation"):
        if key in tags:
            del tags[key]
    for field, key in _ASF_TEXT.items():
        v = getattr(f, field)
        if v:
            tags[key] = [v]
    artists = f.artists or ([f.artist] if f.artist else [])
    if artists:
        tags["Author"] = artists
    if f.track_no is not None:
        tags["WM/TrackNumber"] = [str(f.track_no)]
        if f.track_total:
            tags["TotalTracks"] = [str(f.track_total)]
    if f.disc_no is not None:
        tags["WM/PartOfSet"] = [_pair(f.disc_no, f.disc_total)]
    if f.compilation:
        tags["WM/IsCompilation"] = ["1"]
    if cover is not None:
        tags["WM/Picture"] = [_asf_picture(cover)]


def _asf_picture(data: bytes):
    import struct

    from mutagen.asf import ASFByteArrayAttribute
    mime = _mime(data).encode("utf-16-le") + b"\x00\x00"
    desc = b"\x00\x00"
    return ASFByteArrayAttribute(struct.pack("<bi", 3, len(data)) + mime + desc + data)


def _asf_cover(tags) -> bytes | None:
    for v in tags.get("WM/Picture", []):
        raw = bytes(v.value)
        _, size = __import__("struct").unpack("<bi", raw[:5])
        pos = 5
        for _ in range(2):  # mime, description: UTF-16 null-terminated
            while raw[pos:pos + 2] != b"\x00\x00":
                pos += 2
            pos += 2
        return raw[pos:pos + size]
    return None


# ---------------- public API ----------------
def _mime(data: bytes) -> str:
    return "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"


def read_tags(path: Path) -> TagFields:
    f = _open(path)
    fam = family(f)
    raw = {"id3": _read_id3, "mp4": _read_mp4, "asf": _read_asf, "vorbis": _read_vorbis}[fam](f.tags)
    return TagFields(**{k: v for k, v in raw.items() if v is not None})


def read_cover(path: Path) -> bytes | None:
    f = _open(path)
    fam = family(f)
    tags = f.tags
    if fam == "id3" and tags is not None:
        apics = tags.getall("APIC")
        front = [a for a in apics if a.type == 3] or apics
        return bytes(front[0].data) if front else None
    if fam == "mp4" and tags is not None and tags.get("covr"):
        return bytes(tags["covr"][0])
    if fam == "asf" and tags is not None:
        return _asf_cover(tags)
    if isinstance(f, FLAC) and f.pictures:
        front = [p for p in f.pictures if p.type == 3] or f.pictures
        return front[0].data
    if tags is not None:
        for b64 in tags.get("METADATA_BLOCK_PICTURE", []) or tags.get("metadata_block_picture", []):
            return Picture(base64.b64decode(b64)).data
    return None


def write_tags(path: Path, fields: TagFields, cover: bytes | None = None) -> None:
    """Write all fields (absent ones are cleared) atomically: temp copy in the same folder, then rename."""
    _open(path)  # validate before copying
    tmp = path.with_name(f".{path.name}{TMP_SUFFIX}")
    try:
        shutil.copy2(path, tmp)
        f = mutagen.File(tmp)
        fam = family(f)
        if f.tags is None:
            try:
                f.add_tags()
            except ID3NoHeaderError:
                f.tags = ID3()
        if fam == "id3":
            _write_id3(f.tags, fields, cover)
            f.save(v2_version=4)
        elif fam == "mp4":
            _write_mp4(f.tags, fields, cover)
            f.save()
        elif fam == "asf":
            _write_asf(f.tags, fields, cover)
            f.save()
        else:
            _write_vorbis(f, f.tags, fields, cover)
            f.save()
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
