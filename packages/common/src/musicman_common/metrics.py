"""Prometheus metrics: HTTP counts and latencies per route template."""
import logging
import time

from fastapi import FastAPI, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, Counter, Histogram, generate_latest

access_log = logging.getLogger("musicman.access")


def _get_or_create(cls, name, doc, labels):
    existing = REGISTRY._names_to_collectors.get(name)
    if existing is not None:
        return existing
    return cls(name, doc, labels)


REQUESTS = _get_or_create(Counter, "http_requests", "HTTP requests", ["service", "route", "method", "status"])
LATENCY = _get_or_create(Histogram, "http_request_duration_seconds", "HTTP request latency",
                         ["service", "route", "method"])


def _route_template(request: Request) -> str:
    route = request.scope.get("route")
    return getattr(route, "path", None) or "unmatched"


def install_metrics(app: FastAPI, service: str) -> None:
    @app.middleware("http")
    async def _measure(request: Request, call_next):
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            elapsed = time.perf_counter() - start
            route = _route_template(request)
            REQUESTS.labels(service, route, request.method, str(status)).inc()
            LATENCY.labels(service, route, request.method).observe(elapsed)
            access_log.info("request", extra={"method": request.method, "path": request.url.path,
                                              "status": status, "duration_ms": round(elapsed * 1000, 1)})

    @app.get("/metrics", include_in_schema=False)
    async def _metrics():
        return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)
