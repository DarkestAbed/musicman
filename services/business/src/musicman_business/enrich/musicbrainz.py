"""MusicBrainz web service (JSON). Search releases and recordings; look up a release's tracks."""
from dataclasses import dataclass, field

import httpx

from ..duplicates import normalise
from .http import call
from .ratelimit import RateLimiter

BASE = "https://musicbrainz.org/ws/2"
COVER = "https://coverartarchive.org/release/{}/front-500"
DURATION_TOLERANCE = 3.0


@dataclass
class Track:
    disc: int
    position: int
    title: str
    length: float | None
    recording_id: str
    artist: str | None
    artist_id: str | None


@dataclass
class Release:
    id: str
    title: str
    artist: str | None
    artist_id: str | None
    date: str | None
    release_group_id: str | None
    tracks: list[Track] = field(default_factory=list)
    disc_track_counts: dict[int, int] = field(default_factory=dict)

    @property
    def disc_total(self) -> int:
        return len(self.disc_track_counts) or 1


def credit(ac: list | None) -> tuple[str | None, str | None]:
    if not ac:
        return None, None
    name = "".join(c.get("name", "") + c.get("joinphrase", "") for c in ac).strip() or None
    first = (ac[0].get("artist") or {}).get("id")
    return name, first


def parse_release(j: dict) -> Release:
    artist, artist_id = credit(j.get("artist-credit"))
    rel = Release(j["id"], j.get("title", ""), artist, artist_id, j.get("date") or None,
                  (j.get("release-group") or {}).get("id"))
    for m in j.get("media", []):
        disc = int(m.get("position") or 1)
        tracks = m.get("tracks") or m.get("track") or []
        rel.disc_track_counts[disc] = int(m.get("track-count") or len(tracks))
        for t in tracks:
            r = t.get("recording") or {}
            a, aid = credit(r.get("artist-credit") or t.get("artist-credit"))
            length = t.get("length") or r.get("length")
            rel.tracks.append(Track(disc, int(t.get("position") or t.get("number") or 0), t.get("title") or
                                    r.get("title", ""), length / 1000 if length else None, r.get("id", ""), a, aid))
    return rel


def fields_from_track(rel: Release, t: Track) -> dict:
    f = {"title": t.title, "artist": t.artist or rel.artist, "album": rel.title,
         "album_artist": rel.artist, "track_no": t.position, "track_total": rel.disc_track_counts.get(t.disc),
         "disc_no": t.disc, "disc_total": rel.disc_total, "date": rel.date, "mb_recording_id": t.recording_id,
         "mb_release_id": rel.id, "mb_release_group_id": rel.release_group_id,
         "mb_artist_id": t.artist_id or rel.artist_id, "mb_album_artist_id": rel.artist_id,
         "cover_url": COVER.format(rel.id)}
    return {k: v for k, v in f.items() if v not in (None, "")}


def _q(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


class MusicBrainz:
    def __init__(self, http: httpx.AsyncClient, limiter: RateLimiter, user_agent: str):
        self.http, self.limiter = http, limiter
        self.headers = {"User-Agent": user_agent, "Accept": "application/json"}

    async def _get(self, path: str, params: dict) -> dict | None:
        r = await call(self.http, "musicbrainz", self.limiter, "GET", f"{BASE}{path}",
                       params={**params, "fmt": "json"}, headers=self.headers)
        return None if r.status_code == 404 else r.json()

    async def search_releases(self, album: str, artist: str | None, track_count: int) -> list[dict]:
        q = f"release:{_q(album)}" + (f" AND artist:{_q(artist)}" if artist else "")
        j = await self._get("/release", {"query": q, "limit": 10}) or {}
        out = []
        for r in j.get("releases", []):
            name, _ = credit(r.get("artist-credit"))
            score = (r.get("score") or 0) / 100
            if r.get("track-count") and r["track-count"] < track_count:
                score -= 0.2
            out.append({"id": r["id"], "title": r.get("title"), "artist": name, "date": r.get("date"),
                        "country": r.get("country"), "track_count": r.get("track-count"), "score": round(score, 3)})
        return sorted(out, key=lambda c: c["score"], reverse=True)

    async def get_release(self, release_id: str) -> Release | None:
        j = await self._get(f"/release/{release_id}", {"inc": "recordings+artist-credits+release-groups"})
        return parse_release(j) if j else None

    def _recording_candidate(self, r: dict, album: str | None, duration: float | None, score: float) -> dict:
        artist, artist_id = credit(r.get("artist-credit"))
        fields = {"title": r.get("title"), "artist": artist, "mb_recording_id": r.get("id"),
                  "mb_artist_id": artist_id}
        releases = r.get("releases") or []
        chosen = next((x for x in releases if album and normalise(x.get("title")) == normalise(album)),
                      releases[0] if releases else None)
        if chosen:
            rel = parse_release(chosen)
            rel_artist, rel_artist_id = credit(chosen.get("artist-credit"))
            fields |= {"album": rel.title, "date": rel.date, "mb_release_id": rel.id,
                       "mb_release_group_id": rel.release_group_id, "album_artist": rel_artist,
                       "mb_album_artist_id": rel_artist_id, "cover_url": COVER.format(rel.id)}
            if rel.tracks:
                fields |= {"track_no": rel.tracks[0].position, "disc_no": rel.tracks[0].disc,
                           "track_total": rel.disc_track_counts.get(rel.tracks[0].disc)}
        length = r.get("length")
        if duration and length and abs(length / 1000 - duration) > DURATION_TOLERANCE:
            score -= 0.3
        return {"score": round(score, 3), "fields": {k: v for k, v in fields.items() if v not in (None, "")}}

    async def search_recordings(self, title: str, artist: str | None, album: str | None,
                                duration: float | None) -> list[dict]:
        q = f"recording:{_q(title)}" + (f" AND artist:{_q(artist)}" if artist else "")
        if album:
            q += f" AND release:{_q(album)}"
        j = await self._get("/recording", {"query": q, "limit": 10}) or {}
        cands = [self._recording_candidate(r, album, duration, (r.get("score") or 0) / 100)
                 for r in j.get("recordings", [])]
        return sorted(cands, key=lambda c: c["score"], reverse=True)

    async def recording(self, recording_id: str, score: float, duration: float | None) -> dict | None:
        j = await self._get(f"/recording/{recording_id}", {"inc": "releases+artist-credits+media+release-groups"})
        return self._recording_candidate(j, None, duration, score) if j else None
