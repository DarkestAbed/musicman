"""Business metrics (spec §12): files scanned, file actions, duplicate groups, batch sizes and durations.

External API calls are counted in enrich/http.py.
"""
from prometheus_client import REGISTRY, Counter, Histogram


def _metric(cls, name, doc, labels=(), **kw):
    return REGISTRY._names_to_collectors.get(name) or cls(name, doc, labels, **kw)


FILES_SCANNED = _metric(Counter, "musicman_files_scanned", "Audio files read by scans", ["root"])
FILE_ACTIONS = _metric(Counter, "musicman_file_actions", "File actions (tag writes, moves, copies, removals...)",
                       ["action", "outcome"])
DUPLICATE_GROUPS = _metric(Counter, "musicman_duplicate_groups_found", "Duplicate groups found by detection")
BATCH_ITEMS = _metric(Histogram, "musicman_batch_items", "Items processed per batch",
                      buckets=(1, 5, 10, 50, 100, 500, 1000, 5000, 10000, 50000))
BATCH_SECONDS = _metric(Histogram, "musicman_batch_seconds", "Batch duration",
                        buckets=(0.1, 0.5, 1, 5, 15, 60, 300, 900, 3600))
