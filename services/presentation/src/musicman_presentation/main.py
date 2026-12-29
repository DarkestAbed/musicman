"""presentation service: FastHTML + HTMX. Talks only to business.

Run with: uvicorn --factory musicman_presentation.main:build_app
"""
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fasthtml.common import FastHTML, RedirectResponse, to_xml
from musicman_common.app import create_app
from musicman_common.errors import AppError
from musicman_common.requestid import get_request_id
from starlette.responses import HTMLResponse
from starlette.staticfiles import StaticFiles

from .client import BusinessClient
from .components.errors import ErrorBanner, ServiceDown
from .components.layout import HEADERS, Page
from .pages import activity, batch, copy, duplicates, edit, files, incoming, library, removed, upload

PAGES = [batch, incoming, removed, edit, library, duplicates, files, activity, upload, copy]
log = logging.getLogger("musicman.errors")


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _allowed_hosts() -> set[str]:
    """ALLOWED_ORIGINS: extra addresses the GUI is reached at (e.g. behind a proxy that rewrites Host)."""
    from urllib.parse import urlsplit
    out = set()
    for entry in os.environ.get("ALLOWED_ORIGINS", "").split(","):
        entry = entry.strip()
        if entry:
            out.add(urlsplit(entry).netloc if "://" in entry else entry)
    return out


def _same_origin_only(app):
    """No logins, so refuse changes requested by other sites' pages (browsers always send Origin then)."""
    from urllib.parse import urlsplit
    allowed = _allowed_hosts()

    async def wrapped(scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in SAFE_METHODS:
            headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
            origin = headers.get("origin")
            if origin and urlsplit(origin).netloc not in {headers.get("host"), *allowed}:
                log.warning("refused cross-site request", extra={"origin": origin, "path": scope.get("path")})
                resp = HTMLResponse("Refused: this request came from another site.", status_code=403)
                return await resp(scope, receive, send)
        await app(scope, receive, send)
    return wrapped


def _swallow_after_response(app):
    """Starlette re-raises an exception after its handler has answered; log it once and stop there."""
    async def wrapped(scope, receive, send):
        done = False

        async def tracking(message):
            nonlocal done
            if message["type"] == "http.response.body" and not message.get("more_body"):
                done = True
            await send(message)
        try:
            await app(scope, receive, tracking)
        except Exception:
            if not done:
                raise
            log.exception("unhandled error (shown to the user as a banner)")
    return wrapped


def _full_page(fh: FastHTML, title: str, *content) -> str:
    from fasthtml.common import Body, Head, Html
    title_el, *rest = Page(title, *content)
    return "<!doctype html>" + to_xml(Html(Head(title_el, *fh.hdrs), Body(*rest)))


def build_app(business_url: str | None = None, transport=None):
    client = BusinessClient(business_url or os.environ.get("BUSINESS_URL", "http://business:8000"), transport)

    async def app_error(req, exc: AppError):
        if exc.kind == "service_unavailable":
            body = ServiceDown((exc.detail or {}).get("service", "business"))
        else:
            body = ErrorBanner(exc.body())
        if req.headers.get("HX-Request"):
            return HTMLResponse(to_xml(body), headers={"HX-Retarget": "#errors", "HX-Reswap": "innerHTML"})
        return HTMLResponse(_full_page(fh, "Error", body), status_code=exc.status)

    async def unexpected(req, exc: Exception):
        body = ErrorBanner({"message": "Something went wrong on this page. Check the logs with the request ID.",
                            "request_id": get_request_id()})
        if req.headers.get("HX-Request"):
            return HTMLResponse(to_xml(body), headers={"HX-Retarget": "#errors", "HX-Reswap": "innerHTML"})
        return HTMLResponse(_full_page(fh, "Error", body), status_code=500)

    fh = FastHTML(default_hdrs=False, hdrs=HEADERS, exception_handlers={AppError: app_error, Exception: unexpected},
                  secret_key="musicman", key_fname=None)
    rt = fh.route

    @rt("/")
    def index():
        return RedirectResponse("/incoming", status_code=303)

    for page in PAGES:
        page.register(rt, client)

    async def ready_check() -> dict[str, bool]:
        return {"business": await client.ping()}

    @asynccontextmanager
    async def lifespan(_):
        yield
        await client.aclose()

    app = create_app("presentation", ready_check, lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
    app.mount("/", _same_origin_only(_swallow_after_response(fh)))
    return app
