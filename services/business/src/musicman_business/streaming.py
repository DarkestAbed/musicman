"""Batch streaming: one NDJSON line per file as it finishes, then a summary line.

A file that has started is always finished, even if the browser goes away: work is shielded from
cancellation, and only the files after it are skipped.
"""
import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any

from fastapi.responses import StreamingResponse
from musicman_common.errors import AppError
from musicman_common.requestid import get_request_id

from .metrics import BATCH_ITEMS, BATCH_SECONDS

log = logging.getLogger("musicman.batch")
_inflight: set[asyncio.Task] = set()


@dataclass
class ItemResult:
    file_id: int | None
    path: str
    message: str
    ok: bool = True
    error: dict | None = None


def _line(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False) + "\n"


Summary = Callable[[int, int], Awaitable[dict | None]]   # extra fields for the summary line


async def batch_lines(items: Iterable[Any], handle: Callable[[Any], Awaitable[ItemResult]],
                      ident: Callable[[Any], int | None] | None = None,
                      on_summary: Summary | None = None) -> AsyncIterator[str]:
    done, failures = 0, []
    start = time.perf_counter()
    try:
        async for line in _lines(items, handle, ident, failures):
            if line is None:
                done += 1
            else:
                yield line
        extra = await on_summary(done, len(failures)) if on_summary is not None else None
        yield _line({"type": "summary", "done": done, "failed": len(failures), "failures": failures,
                     **(extra or {})})
    finally:
        BATCH_ITEMS.observe(done + len(failures))
        BATCH_SECONDS.observe(time.perf_counter() - start)


async def _lines(items, handle, ident, failures: list) -> AsyncIterator[str | None]:
    """Item lines; a None after an item's line marks it as done."""
    for item in items:
        task = asyncio.ensure_future(handle(item))
        _inflight.add(task)
        task.add_done_callback(_inflight.discard)
        file_id = ident(item) if ident else (item if isinstance(item, int) else None)
        try:
            res = await asyncio.shield(task)
        except asyncio.CancelledError:
            log.info("batch cancelled by client; finishing current item", extra={"file_id": file_id})
            raise
        except AppError as exc:
            res = ItemResult(file_id, (exc.detail or {}).get("path", "") if isinstance(exc.detail, dict) else "",
                             exc.message, ok=False, error=exc.body())
        except Exception:
            log.exception("batch item failed", extra={"file_id": file_id})
            res = ItemResult(file_id, "", "Something went wrong with this file", ok=False,
                             error={"kind": "internal", "message": "Something went wrong with this file",
                                    "detail": None, "request_id": get_request_id()})
        if not res.ok:
            failures.append({"file_id": res.file_id, "path": res.path, "message": res.message})
        yield _line({"type": "item", "file_id": res.file_id, "path": res.path, "ok": res.ok,
                     "message": res.message, "error": res.error})
        if res.ok:
            yield None


def stream_batch(items: Iterable[Any], handle: Callable[[Any], Awaitable[ItemResult]],
                 ident: Callable[[Any], int | None] | None = None, headers: dict | None = None,
                 on_summary: Summary | None = None) -> StreamingResponse:
    return StreamingResponse(batch_lines(items, handle, ident, on_summary), media_type="application/x-ndjson",
                             headers=headers)
