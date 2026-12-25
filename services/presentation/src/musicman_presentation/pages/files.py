from pathlib import PurePosixPath
from urllib.parse import quote

from fasthtml.common import (
    H1,
    A,
    Button,
    Div,
    Form,
    Input,
    Label,
    Li,
    Option,
    P,
    Select,
    Small,
    Span,
    Strong,
    Table,
    Tbody,
    Td,
    Th,
    Thead,
    Tr,
    Ul,
)
from musicman_common.errors import AppError

from ..components.layout import Page, Spinner


def _href(root: str, path: str) -> str:
    return f"/files?root={quote(root)}&path={quote(path, safe='/')}"


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def register(rt, client):
    @rt("/files")
    async def get(root: str = "incoming", path: str = ""):
        roots = await client.get("/fs/roots")
        listing = await client.get("/fs/list", root=root, path=path)
        crumbs, acc = [A(next((r["label"] for r in roots if r["name"] == root), root), href=_href(root, ""))], ""
        for part in PurePosixPath(path).parts:
            acc = f"{acc}/{part}" if acc else part
            crumbs += [" / ", A(part, href=_href(root, acc))]
        join = (lambda n: f"{path}/{n}") if path else (lambda n: n)
        rows = [Tr(Td(Input(type="checkbox", name="items", value=f"{root}|{join(d)}")),
                   Td(A(f"📁 {d}", href=_href(root, join(d)))), Td("")) for d in listing["dirs"]]
        rows += [Tr(Td(Input(type="checkbox", name="items", value=f"{root}|{join(f['name'])}")),
                    Td(f["name"]), Td(_size(f["size"]), cls="muted")) for f in listing["files"]]
        targets = [r for r in roots if r["name"] != "removed"]
        dest = Div(cls="actions")(
            Label("Destination ", Select(name="to_root")(*[Option(r["label"], value=r["name"]) for r in targets])),
            Input(name="to_path", placeholder="folder inside it (optional)"),
            Button("Copy here", hx_post="/batch/start", hx_vals='{"action": "copy"}', hx_include="#fsel",
                   hx_target="#batch", type="button"),
            Button("Move here", hx_post="/files/move", hx_include="#fsel", hx_target="#batch", type="button",
                   hx_confirm="Move the selected items?"),
            Spinner())
        return Page("Files", H1("Files"),
                    Div(cls="actions")(*[A(r["label"], href=_href(r["name"], ""),
                                           cls="active" if r["name"] == root else "") for r in roots]),
                    P(*crumbs),
                    Form(id="fsel")(Table(Thead(Tr(Th(""), Th("Name"), Th("Size"))), Tbody(*rows)), dest),
                    P(Small("Copy never removes the original. Moving in or out of the library here skips the "
                            "tag workflow.", cls="muted")),
                    Div(id="batch"), active="/files")

    @rt("/files/move", methods=["post"])
    async def move(req):
        form = await req.form()
        results, moved = [], 0
        for item in form.getlist("items"):
            if "|" not in item:
                continue
            root, path = item.split("|", 1)
            try:
                await client.post("/fs/move", {"root": root, "path": path, "to_root": form.get("to_root"),
                                               "to_path": form.get("to_path", "")})
                moved += 1
                results.append(Li(Span("✓ ", cls="row-ok"), path))
            except AppError as exc:
                if exc.kind == "service_unavailable":
                    raise
                results.append(Li(Span("✗ ", cls="row-failed"), path, f": {exc.message}"))
        return Div(Strong(f"{moved} moved"), Ul(*results))
