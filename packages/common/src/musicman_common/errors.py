"""One error shape across all services."""
import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .requestid import get_request_id

log = logging.getLogger("musicman.errors")


class AppError(Exception):
    def __init__(self, kind: str, message: str, status: int = 400, detail: Any = None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status
        self.detail = detail

    def body(self) -> dict:
        return {"kind": self.kind, "message": self.message, "detail": self.detail,
                "request_id": get_request_id()}


def error_response(kind: str, message: str, status: int, detail: Any = None) -> JSONResponse:
    return JSONResponse(
        {"error": {"kind": kind, "message": message, "detail": detail, "request_id": get_request_id()}},
        status_code=status,
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        log.info("app error", extra={"kind": exc.kind, "status": exc.status})
        return error_response(exc.kind, exc.message, exc.status, exc.detail)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException):
        kind = "not_found" if exc.status_code == 404 else "http_error"
        return error_response(kind, str(exc.detail), exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        return error_response("invalid_request", "The request was not valid", 422,
                              jsonable(exc.errors()))


def jsonable(value):
    from fastapi.encoders import jsonable_encoder
    return jsonable_encoder(value, custom_encoder={Exception: str})
