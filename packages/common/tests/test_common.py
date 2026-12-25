import json
import logging

import pytest
from fastapi.testclient import TestClient
from musicman_common.app import create_app
from musicman_common.errors import AppError


async def _ready_ok():
    return {"db": True}


async def _ready_bad():
    return {"db": False}


def _make(ready):
    app = create_app("test", ready)

    @app.get("/boom")
    async def boom():
        raise AppError("file_missing", "gone", 404)

    @app.get("/crash")
    async def crash():
        raise RuntimeError("secret internals")

    return app


@pytest.fixture
def client():
    return TestClient(_make(_ready_ok), raise_server_exceptions=False)


@pytest.fixture
def client_not_ready():
    return TestClient(_make(_ready_bad), raise_server_exceptions=False)


def test_request_id_generated_and_echoed(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert len(r.headers["X-Request-ID"]) >= 16


def test_request_id_reused(client):
    assert client.get("/health", headers={"X-Request-ID": "abc"}).headers["X-Request-ID"] == "abc"


def test_app_error_shape(client):
    r = client.get("/boom")
    assert r.status_code == 404
    assert r.json() == {
        "error": {"kind": "file_missing", "message": "gone", "detail": None,
                  "request_id": r.headers["X-Request-ID"]}
    }


def test_unhandled_error_is_500_shape(client):
    r = client.get("/crash")
    assert r.status_code == 500
    body = r.json()["error"]
    assert body["kind"] == "internal"
    assert "secret internals" not in body["message"] and "Traceback" not in body["message"]
    assert body["request_id"] == r.headers["X-Request-ID"]


def test_ready_reports_checks(client_not_ready):
    r = client_not_ready.get("/ready")
    assert r.status_code == 503 and r.json() == {"status": "not_ready", "checks": {"db": False}}


def test_ready_ok(client):
    r = client.get("/ready")
    assert r.status_code == 200 and r.json() == {"status": "ready", "checks": {"db": True}}


def test_metrics_exposed(client):
    client.get("/health")
    text = client.get("/metrics").text
    assert "http_requests_total" in text and 'route="/health"' in text


def test_log_line_is_json_with_request_id(client, capsys):
    client.get("/health", headers={"X-Request-ID": "rid1"})
    lines = [json.loads(x) for x in capsys.readouterr().out.strip().splitlines() if x.startswith("{")]
    access = [x for x in lines if x.get("path") == "/health"][-1]
    assert access["request_id"] == "rid1" and access["service"] == "test"
    assert {"ts", "level", "msg", "method", "status", "duration_ms"} <= access.keys()


def test_logger_respects_level(monkeypatch, capsys):
    from musicman_common.logging import setup_logging
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    setup_logging("lvl")
    logging.getLogger("x").info("hidden")
    logging.getLogger("x").warning("shown")
    out = capsys.readouterr().out
    assert "shown" in out and "hidden" not in out
