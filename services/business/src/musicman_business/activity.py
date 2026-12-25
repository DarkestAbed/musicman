"""Activity logging. Never raises: a failed log write must not fail the file action."""
import logging

from musicman_common.requestid import get_request_id

log = logging.getLogger("musicman.activity")


async def record(data, action: str, outcome: str, file_id: int | None = None, src: str | None = None,
                 dst: str | None = None, error: str | None = None) -> None:
    entry = {"action": action, "outcome": outcome, "file_id": file_id, "src": src, "dst": dst, "error": error,
             "request_id": get_request_id()}
    log.info("activity", extra={k: v for k, v in entry.items() if k != "request_id"})
    try:
        await data.log_activity(entry)
    except Exception:
        log.warning("couldn't store activity entry", exc_info=True)
