"""One place for outbound HTTP: rate limits, metrics, and turning failures into per-file errors."""
import time

import httpx
from musicman_common.errors import AppError
from prometheus_client import REGISTRY, Counter, Histogram

from .ratelimit import RateLimiter

PROVIDER_NAMES = {"musicbrainz": "MusicBrainz", "acoustid": "AcoustID", "coverart": "Cover Art Archive"}


def _metric(cls, name, doc, labels):
    return REGISTRY._names_to_collectors.get(name) or cls(name, doc, labels)


CALLS = _metric(Counter, "musicman_external_calls", "External API calls", ["provider", "outcome"])
SECONDS = _metric(Histogram, "musicman_external_call_seconds", "External API latency", ["provider"])


async def call(http: httpx.AsyncClient, provider: str, limiter: RateLimiter | None, method: str, url: str,
               **kw) -> httpx.Response:
    """Rate-limited request. 404 is returned to the caller; network errors, 429 and 5xx raise external_api."""
    if limiter is not None:
        await limiter.acquire()
    start = time.perf_counter()
    name = PROVIDER_NAMES.get(provider, provider)
    try:
        r = await http.request(method, url, **kw)
    except httpx.HTTPError as exc:
        CALLS.labels(provider, "error").inc()
        raise AppError("external_api", f"{name} is unreachable: {exc.__class__.__name__}", 502,
                       {"provider": provider}) from exc
    finally:
        SECONDS.labels(provider).observe(time.perf_counter() - start)
    if r.status_code == 429 or r.status_code >= 500:
        CALLS.labels(provider, "error").inc()
        raise AppError("external_api", f"{name} is unavailable right now (HTTP {r.status_code})", 502,
                       {"provider": provider})
    if r.status_code >= 400 and r.status_code != 404:
        CALLS.labels(provider, "error").inc()
        raise AppError("external_api", f"{name} rejected the request (HTTP {r.status_code})", 502,
                       {"provider": provider})
    CALLS.labels(provider, "ok").inc()
    return r
