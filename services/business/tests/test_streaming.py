import asyncio
import json

from musicman_business.streaming import ItemResult, batch_lines, stream_batch
from musicman_common.errors import AppError


async def _collect(agen):
    return [json.loads(line) async for line in agen]


async def test_stream_lines_and_summary():
    async def handle(i):
        if i == 2:
            raise AppError("x", "bad")
        return ItemResult(file_id=i, path=f"p{i}", message="done")

    lines = await _collect(batch_lines([1, 2, 3], handle))
    assert [(x["type"], x.get("ok")) for x in lines] == [("item", True), ("item", False), ("item", True),
                                                         ("summary", None)]
    assert lines[1]["error"]["kind"] == "x" and lines[1]["file_id"] == 2
    assert lines[3]["done"] == 2 and lines[3]["failed"] == 1
    assert lines[3]["failures"] == [{"file_id": 2, "path": "", "message": "bad"}]


async def test_unexpected_exception_is_internal_item():
    async def handle(i):
        raise ValueError("boom")
    lines = await _collect(batch_lines([1], handle))
    assert lines[0]["error"]["kind"] == "internal" and lines[1]["failed"] == 1


async def test_disconnect_finishes_current_item():
    started, finished = [], []
    gate = asyncio.Event()

    async def handle(i):
        started.append(i)
        if i == 2:
            gate.set()
            await asyncio.sleep(0.05)
        finished.append(i)
        return ItemResult(file_id=i, path="", message="")

    async def consume():
        async for _ in batch_lines([1, 2, 3], handle):
            pass

    task = asyncio.create_task(consume())
    await gate.wait()
    task.cancel()  # browser went away while item 2 runs
    await asyncio.sleep(0.1)
    assert finished == [1, 2] and started == [1, 2]


def test_stream_batch_media_type():
    async def handle(i):
        return ItemResult(file_id=i, path="", message="")
    r = stream_batch([1], handle)
    assert r.media_type == "application/x-ndjson"


async def test_activity_record_never_raises():
    from musicman_business.activity import record

    class Broken:
        async def log_activity(self, entry):
            raise AppError("service_unavailable", "down", 503)
    await record(Broken(), "move", "ok", file_id=1)  # must not raise


async def test_two_batches_never_work_on_the_same_file_at_once():
    active, overlap = set(), []

    async def handle(i):
        if i in active:
            overlap.append(i)
        active.add(i)
        await asyncio.sleep(0.02)
        active.discard(i)
        return ItemResult(file_id=i, path="", message="ok")
    await asyncio.gather(_collect(batch_lines([1, 2], handle)), _collect(batch_lines([1, 2], handle)))
    assert overlap == []
