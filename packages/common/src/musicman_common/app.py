"""create_app: every service gets the same logging, request IDs, errors, metrics and health."""
from fastapi import FastAPI

from .errors import install_error_handlers
from .health import ReadyCheck, health_router
from .logging import setup_logging
from .metrics import install_metrics
from .requestid import RequestIdMiddleware


def create_app(service: str, ready_check: ReadyCheck, **kwargs) -> FastAPI:
    setup_logging(service)
    app = FastAPI(title=f"musicman-{service}", **kwargs)
    install_error_handlers(app)
    install_metrics(app, service)
    app.include_router(health_router(ready_check))
    app.add_middleware(RequestIdMiddleware)  # outermost: ID exists for everything below
    return app
