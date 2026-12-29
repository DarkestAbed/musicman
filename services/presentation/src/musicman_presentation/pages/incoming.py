from fasthtml.common import H1, Button, Div, Form, Hidden, P, Span

from ..components.layout import Page, Spinner
from ..components.tables import FileTable
from .upload import UploadForm

PAGE_SIZE = 100
ACTIVE = "new,needs_review,ready,duplicate,error"
FILTERS = [("", "All"), ("needs_review", "Needs review"), ("ready", "Ready"), ("duplicate", "Duplicate"),
           ("error", "Error")]


def StatusFilter(current: str):
    from fasthtml.common import A, Nav
    return Nav(cls="actions")(*[
        Span(label, cls="current") if value == current else A(label, href=f"/incoming?status={value}" if value
                                                              else "/incoming")
        for value, label in FILTERS])


def Pager(base: str, page: int, total: int):
    from fasthtml.common import A
    pages = max(1, -(-total // PAGE_SIZE))
    return Div(cls="actions")(
        A("← Previous", href=f"{base}page={page - 1}") if page > 1 else None,
        Span(f"Page {page} of {pages} · {total} files"),
        A("Next →", href=f"{base}page={page + 1}") if page < pages else None)


def register(rt, client):
    @rt("/incoming")
    async def get(page: int = 1, status: str = ""):
        status = status if status in dict(FILTERS) else ""
        data = await client.get("/files", root="incoming", status=status or ACTIVE, offset=(page - 1) * PAGE_SIZE,
                                limit=PAGE_SIZE)
        actions = Div(cls="actions")(
            Button("Rescan", hx_post="/batch/start", hx_vals='{"action": "scan", "root": "incoming", "manual": "1"}',
                   hx_target="#batch", type="button"),
            Button("Look up tags online", hx_post="/batch/start", hx_vals='{"action": "enrich"}',
                   hx_include="#sel", hx_target="#batch", type="button"),
            Button("Edit", formaction="/edit", formmethod="get", type="submit"),
            Button("Find duplicates", hx_post="/batch/start", hx_vals='{"action": "detect"}',
                   hx_target="#batch", type="button"),
            Button("Move to library", hx_post="/batch/start", hx_vals='{"action": "move"}', hx_include="#sel",
                   hx_target="#batch", type="button"),
            Button("Remove", hx_post="/batch/start", hx_vals='{"action": "remove"}', hx_include="#sel",
                   hx_target="#batch", type="button", hx_confirm="Move the selected files to removed?"),
            Spinner())
        return Page("Incoming",
                    H1("Incoming"),
                    P(f"{data['total']} files waiting.", cls="muted"),
                    StatusFilter(status),
                    Div(UploadForm(), id="upload-area"),
                    Form(id="sel", action="/edit", method="get")(actions, FileTable(data["items"])),
                    Pager(f"/incoming?status={status}&" if status else "/incoming?", page, data["total"]),
                    # opening the page scans incoming/ for new or changed files (streamed like any batch)
                    Div(id="batch", hx_post="/batch/start", hx_trigger="load", hx_swap="innerHTML",
                        hx_vals='{"action": "scan", "root": "incoming"}'),
                    Hidden(id="page", value=str(page)),
                    active="/incoming")
