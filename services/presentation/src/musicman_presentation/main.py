"""presentation service: FastHTML + HTMX. Talks only to business.

Run with: uvicorn --factory musicman_presentation.main:build_app
"""
import os
from contextlib import asynccontextmanager

from fasthtml.common import FastHTML, RedirectResponse, to_xml
from musicman_common.app import create_app
from musicman_common.errors import AppError
from starlette.responses import HTMLResponse

from .client import BusinessClient
from .components.errors import ErrorBanner, ServiceDown
from .components.layout import HEADERS, Page
from .pages import activity, batch, duplicates, edit, files, incoming, library, removed, upload

PAGES = [batch, incoming, removed, edit, library, duplicates, files, activity, upload]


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

    fh = FastHTML(htmx4=False, hdrs=HEADERS, exception_handlers={AppError: app_error}, secret_key="musicman",
                  key_fname=None)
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
    app.mount("/", fh)
    return app
