"""Batch progress: the browser opens an SSE stream; we relay the business NDJSON stream as events.

POST /batch/start only remembers what to run under a one-time token. The work starts when the browser
connects to /batch/stream/<token>, inside that request — no background jobs.
"""
import secrets
import time

from fasthtml.common import sse_message
from musicman_common.errors import AppError

from .components.errors import ErrorBanner
from .components.progress import progress_view, row_view, summary_view

TOKEN_TTL = 600
_pending: dict[str, tuple[float, str, dict, int | None]] = {}


def remember(path: str, body: dict, total: int | None) -> str:
    now = time.monotonic()
    for t, (ts, *_) in list(_pending.items()):
        if now - ts > TOKEN_TTL:
            _pending.pop(t, None)
    token = secrets.token_urlsafe(16)
    _pending[token] = (now, path, body, total)
    return token


async def relay(client, token: str):
    job = _pending.pop(token, None)
    if job is None:
        yield sse_message(ErrorBanner({"message": "This batch link has expired; start it again."}),
                          event="summary")
        yield sse_message("finished", event="done")
        return
    _, path, body, total = job
    done = 0
    try:
        async for line in client.stream(path, body):
            if line.get("type") == "item":
                done += 1
                yield sse_message(progress_view(done, total or None), event="progress")
                yield sse_message(row_view(line), event="row")
            elif line.get("type") == "summary":
                yield sse_message(summary_view(line), event="summary")
    except AppError as exc:
        yield sse_message(ErrorBanner(exc.body()), event="summary")
    yield sse_message("finished", event="done")
