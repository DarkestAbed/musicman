"""Tag fields as the edit forms show them."""
FIELDS = [("title", "Title"), ("artist", "Artist"), ("album_artist", "Album artist"), ("album", "Album"),
          ("track_no", "Track"), ("track_total", "Tracks"), ("disc_no", "Disc"), ("disc_total", "Discs"),
          ("date", "Date"), ("genre", "Genre"), ("composer", "Composer"), ("comment", "Comment")]
INT_FIELDS = {"track_no", "track_total", "disc_no", "disc_total"}
ONLINE = ("musicbrainz", "acoustid")
MB_FIELDS = [("mb_recording_id", "MusicBrainz recording"), ("mb_release_id", "MusicBrainz release"),
             ("mb_release_group_id", "MusicBrainz release group"), ("mb_artist_id", "MusicBrainz artist"),
             ("mb_album_artist_id", "MusicBrainz album artist")]
KEEP = ("compilation", "artists", *(name for name, _ in MB_FIELDS))


def best_suggestion_values(suggestions: list[dict]) -> dict:
    """Per field, an online match beats offline cleanup, which beats nothing."""
    out: dict = {}
    for s in sorted(suggestions, key=lambda s: 0 if s["source"] in ONLINE else 1, reverse=True):
        out.update({k: v for k, v in (s.get("fields") or {}).items() if v not in (None, "")})
    return out


def parse_value(field: str, raw: str | None):
    raw = (raw or "").strip()
    if not raw:
        return None
    if field in INT_FIELDS:
        try:
            return int(raw)
        except ValueError:
            return None
    return raw


def fields_from_form(form, base: dict) -> dict:
    """Edited fields from the form; fields the form doesn't show (artists, IDs in batch) come from base."""
    out = {k: base.get(k) for k in KEEP if base.get(k) is not None}
    for name, _ in FIELDS:
        out[name] = parse_value(name, form.get(name))
    for name, _ in MB_FIELDS:
        if name in form:
            out[name] = parse_value(name, form.get(name))
    out["compilation"] = bool(form.get("compilation"))
    return out
