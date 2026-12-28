from fasthtml.common import Div, Input, Span, Table, Tbody, Td, Th, Thead, Tr

CODEC = {"mp3": "MP3", "aac": "AAC", "alac": "ALAC", "flac": "FLAC", "vorbis": "Ogg Vorbis", "opus": "Opus",
         "pcm": "WAV", "wma": "WMA"}


def quality_label(info: dict | None) -> str:
    if not info or not info.get("codec"):
        return ""
    name = CODEC.get(info.get("codec", ""), (info.get("codec") or "").upper())
    if info.get("lossless"):
        return f"{name} {info.get('bit_depth') or 16}-bit/{(info.get('sample_rate') or 0) / 1000:g} kHz"
    return f"{name} {round((info.get('bitrate') or 0) / 1000)} kbps"


def Badge(status: str):
    return Span(status.replace("_", " "), cls=f"badge {status}")


def StatusReason(f: dict):
    """Why a file is in error (e.g. unreadable audio), shown under its badge."""
    reason = (f.get("info") or {}).get("error")
    return Div(reason, cls="muted small") if f.get("status") == "error" and reason else None


def FileTable(items: list[dict], selectable: bool = True):
    head = Tr(Th(Input(type="checkbox", onclick="document.querySelectorAll('input[name=ids]')"
                                               ".forEach(c => c.checked = this.checked)")) if selectable else None,
              Th("Title"), Th("Artist"), Th("Album"), Th("Quality"), Th("Path"), Th("Status"))
    rows = []
    for f in items:
        t = f.get("tags") or {}
        rows.append(Tr(
            Td(Input(type="checkbox", name="ids", value=str(f["id"]))) if selectable else None,
            Td(t.get("title") or Span("(no title)", cls="muted")), Td(t.get("artist") or ""),
            Td(t.get("album") or ""), Td(quality_label(f.get("info"))), Td(f["rel_path"], cls="muted"),
            Td(Badge(f["status"]), StatusReason(f))))
    return Table(Thead(head), Tbody(*rows))
