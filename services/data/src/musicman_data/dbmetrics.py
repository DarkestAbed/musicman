"""DB metrics: file size and row counts at scrape time, plus query latency."""
import logging
import os

from prometheus_client import REGISTRY, Histogram
from prometheus_client.core import GaugeMetricFamily

TABLES = ("files", "suggestions", "duplicate_groups", "activity")


def _histogram():
    existing = REGISTRY._names_to_collectors.get("musicman_db_query_seconds")
    return existing or Histogram("musicman_db_query_seconds", "Time spent in one DB session")


QUERY_SECONDS = _histogram()


class DbCollector:
    def __init__(self, path_fn, connect_fn):
        self.path_fn = path_fn
        self.connect_fn = connect_fn

    def collect(self):
        size = GaugeMetricFamily("musicman_db_size_bytes", "SQLite file size")
        path = self.path_fn()
        size.add_metric([], float(os.path.getsize(path)) if os.path.exists(path) else 0.0)
        yield size
        rows = GaugeMetricFamily("musicman_rows", "Rows per table", labels=["table"])
        try:
            conn = self.connect_fn()
            for t in TABLES:
                rows.add_metric([t], float(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]))
            conn.close()
        except Exception:
            logging.getLogger("musicman.metrics").warning("row count failed", exc_info=True)
        yield rows


_installed: list[DbCollector] = []


def install(path_fn, connect_fn) -> None:
    for c in _installed:  # tests build the app repeatedly
        REGISTRY.unregister(c)
    _installed.clear()
    c = DbCollector(path_fn, connect_fn)
    REGISTRY.register(c)
    _installed.append(c)
