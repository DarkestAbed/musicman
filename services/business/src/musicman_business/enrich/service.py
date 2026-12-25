"""Enrichment: suggestions from MusicBrainz (album-at-once when possible), AcoustID as a fallback."""
import asyncio

import httpx
from musicman_common.errors import AppError

from ..config import Settings
from . import acoustid
from .matching import map_tracks
from .musicbrainz import MusicBrainz
from .ratelimit import ACOUSTID_RATE, MB_RATE, RateLimiter

ACOUSTID_THRESHOLD = 0.8
VERSION = "0.1.0"


class Enricher:
    def __init__(self, settings: Settings, mb_limit: RateLimiter | None = None,
                 acoustid_limit: RateLimiter | None = None, http: httpx.AsyncClient | None = None):
        self.settings = settings
        self.http = http or httpx.AsyncClient(timeout=30.0)
        self.mb_limit = mb_limit or RateLimiter(MB_RATE)
        self.acoustid_limit = acoustid_limit or RateLimiter(ACOUSTID_RATE)
        self.mb = MusicBrainz(self.http, self.mb_limit, f"musicman/{VERSION} ( {settings.mb_contact} )")

    async def aclose(self):
        await self.http.aclose()

    async def album_match(self, group: list[dict], release_id: str | None = None):
        """Returns (release, candidates, mapping file_id -> Track|None) or raises no_match."""
        t = group[0].get("tags") or {}
        candidates = []
        if release_id is None:
            candidates = await self.mb.search_releases(t["album"], t.get("album_artist") or t.get("artist"),
                                                       len(group))
            if not candidates:
                raise AppError("no_match", "No matching album found on MusicBrainz; edit by hand", 404)
            release_id = candidates[0]["id"]
        release = await self.mb.get_release(release_id)
        if release is None:
            raise AppError("no_match", "That release no longer exists on MusicBrainz", 404)
        return release, candidates, map_tracks(group, release)

    async def single_match(self, rec: dict, path) -> tuple[str, list[dict], str | None]:
        """Returns (source, candidates best-first, acoustid_id)."""
        t = rec.get("tags") or {}
        duration = (rec.get("info") or {}).get("duration")
        cands: list[dict] = []
        if t.get("title") and (t.get("artist") or t.get("album_artist")):
            cands = await self.mb.search_recordings(t["title"], t.get("artist") or t.get("album_artist"),
                                                    t.get("album"), duration)
        if cands and cands[0]["score"] >= ACOUSTID_THRESHOLD:
            return "musicbrainz", cands, None
        if self.settings.acoustid_key:
            dur, fp = await asyncio.to_thread(acoustid.fingerprint, path)
            results = await acoustid.lookup(self.http, self.acoustid_limit, self.settings.acoustid_key, dur, fp)
            for res in results[:1]:
                found = []
                for rid in res["recording_ids"][:3]:
                    c = await self.mb.recording(rid, res["score"], duration)
                    if c:
                        found.append(c)
                if found:
                    return "acoustid", found, res["acoustid_id"]
        if cands:
            return "musicbrainz", cands, None
        raise AppError("no_match", "No match found online; edit the tags by hand", 404)

