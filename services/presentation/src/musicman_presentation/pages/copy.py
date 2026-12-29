"""Copy to a drive: pick the destination folder for music selected on the Library page.

musicman knows nothing about devices: the owner opens the drive's music folder (its convention) and
copies there. Files land in the library layout under that folder; nothing is deleted or overwritten.
"""
import json
from pathlib import PurePosixPath
from urllib.parse import urlencode

from fasthtml.common import (
    H1,
    A,
    Button,
    Div,
    Form,
    Hidden,
    Input,
    Label,
    Li,
    Option,
    P,
    Select,
    Span,
    Strong,
    Ul,
)
from musicman_common.errors import AppError
from starlette.responses import RedirectResponse

from ..components.layout import Page, Spinner

SELECTION_FIELDS = ("ids", "album_artist_sel", "album_sel", "all_matches", "q", "scope_album_artist", "scope_album")
# reasons a folder can't take the copy; the page says why and keeps browsing possible
NOT_HERE = {"not_on_a_drive", "not_writable", "not_found", "not_a_copy_destination"}


def selection_from_form(form) -> dict:
    """The business Selection from Library form fields (works for query strings and form posts)."""
    albums = []
    for raw in form.getlist("album_sel"):
        try:
            artist, album = json.loads(raw)
        except (ValueError, TypeError):
            continue
        albums.append({"album_artist": str(artist), "album": str(album)})
    query = None
    if form.get("all_matches"):
        query = {"q": form.get("q") or None, "album_artist": form.get("scope_album_artist") or None,
                 "album": form.get("scope_album") or None}
    return {"file_ids": [int(i) for i in form.getlist("ids") if str(i).isdigit()],
            "album_artists": [a for a in form.getlist("album_artist_sel") if a],
            "albums": albums, "query": query}


def is_empty(sel: dict) -> bool:
    return not (sel["file_ids"] or sel["album_artists"] or sel["albums"] or sel["query"])


def _kept(form) -> list[tuple[str, str]]:
    """The selection fields as they came, to carry through links and forms."""
    return [(k, v) for k in SELECTION_FIELDS for v in form.getlist(k)]


def _href(kept, dest_root: str, dest_path: str) -> str:
    return "/copy?" + urlencode([*kept, ("dest_root", dest_root), ("dest_path", dest_path)])


def _gb(n: int) -> str:
    return f"{n / 1e9:.1f} GB" if n >= 1e8 else f"{n / 1e6:.0f} MB"


def _summary(p: dict) -> P:
    parts = [f"{p['tracks']} tracks", f"{_gb(p['bytes_to_copy'])} to copy"]
    if p["skipped"]:
        parts.append(f"{p['skipped']} already there")
    if p["older"]:
        parts.append(f"{p['older']} older version{'s' if p['older'] != 1 else ''} on the drive (not replaced)")
    if p["conflicts"]:
        parts.append(f"{p['conflicts']} blocked by other files (not overwritten)")
    if p.get("missing"):
        parts.append(f"{p['missing']} missing from the library folder (rescan the library)")
    if p.get("refused"):
        parts.append(f"{p['refused']} outside the library folder (not copied)")
    return P(" · ".join(parts), " · ", Strong(f"{_gb(p['free'])} free"))


def register(rt, client):
    @rt("/copy")
    async def get(req):
        form = req.query_params
        sel, kept = selection_from_form(form), _kept(form)
        if is_empty(sel):
            return Page("Copy to a drive", H1("Copy to a drive"),
                        P("Select some music on the ", A("Library", href="/library"), " page first."))
        dest_root, dest_path = form.get("dest_root") or "media", form.get("dest_path") or ""
        roots = [r for r in await client.get("/fs/roots") if r["name"] == "media" or r["name"].startswith("target:")]
        listing = await client.get("/fs/list", root=dest_root, path=dest_path)
        parts = PurePosixPath(dest_path).parts
        crumbs, acc = [A(dest_root, href=_href(kept, dest_root, ""))], ""
        for part in parts:
            acc = f"{acc}/{part}" if acc else part
            crumbs += [" / ", A(part, href=_href(kept, dest_root, acc))]
        join = (lambda n: f"{dest_path}/{n}") if dest_path else (lambda n: n)
        up = _href(kept, dest_root, str(PurePosixPath(*parts[:-1])) if len(parts) > 1 else "") if parts else None
        try:
            p = await client.post("/library/copy/preview", {"selection": sel, "dest_root": dest_root,
                                                            "dest_path": dest_path})
            status = Div(_summary(p), Form(hx_post="/batch/start", hx_target="#batch")(
                *[Hidden(name=k, value=v) for k, v in kept], Hidden(name="action", value="copy-library"),
                Hidden(name="dest_root", value=dest_root), Hidden(name="dest_path", value=dest_path),
                Hidden(name="count", value=str(p["tracks"])),
                Button("Copy here", disabled=not p["tracks"]), Spinner()))
        except AppError as exc:
            if exc.kind not in NOT_HERE:
                raise
            status = Div(exc.message, cls="warning")
        return Page("Copy to a drive", H1("Copy to a drive"),
                    Form(method="get", action="/copy", cls="actions")(
                        *[Hidden(name=k, value=v) for k, v in kept],
                        Label("Destination ", Select(name="dest_root")(*[
                            Option(r["label"], value=r["name"], selected=r["name"] == dest_root) for r in roots])),
                        Button("Open")),
                    P(*crumbs, cls="muted"),
                    Div(cls="actions")(A("↑ Up", href=up) if up else None,
                                       Form(method="post", action="/copy/mkdir", cls="actions")(
                                           *[Hidden(name=k, value=v) for k, v in kept],
                                           Hidden(name="dest_root", value=dest_root),
                                           Hidden(name="dest_path", value=dest_path),
                                           Input(name="name", placeholder="New folder name", required=True),
                                           Button("New folder"))),
                    Ul(*[Li(A(f"📁 {d}", href=_href(kept, dest_root, join(d)))) for d in listing["dirs"]])
                    if listing["dirs"] else P(Span("No folders here.", cls="muted")),
                    P("Music is copied here in the library layout (Album Artist/Album/NN - Title). "
                      "Nothing on the drive is ever deleted or overwritten.", cls="muted"),
                    status, Div(id="batch"), active="/library")

    @rt("/copy/mkdir", methods=["post"])
    async def mkdir(req):
        form = await req.form()
        made = await client.post("/fs/mkdir", {"root": form.get("dest_root"), "path": form.get("dest_path") or "",
                                               "name": form.get("name") or ""})
        return RedirectResponse(_href(_kept(form), made["root"], made["path"]), status_code=303)
