from urllib.parse import urlencode

from fasthtml.common import H1, A, Button, Div, Form, Hidden, Input, Li, P, Strong, Ul

from ..components.layout import Page, Spinner
from ..components.tables import FileTable
from .incoming import PAGE_SIZE, Pager


def register(rt, client):
    @rt("/library")
    async def get(q: str = "", page: int = 1, album_artist: str | None = None, album: str | None = None):
        data = await client.get("/files", root="music", status="library", q=q or None, album_artist=album_artist,
                                album=album, offset=(page - 1) * PAGE_SIZE, limit=PAGE_SIZE)
        scope = {k: v for k, v in (("q", q), ("album_artist", album_artist), ("album", album)) if v}
        reorg = "/library/reorganise" + ("?" + urlencode({k: v for k, v in scope.items() if k != "q"})
                                         if album_artist or album else "")
        return Page("Library",
                    H1("Library" + (f" · {album_artist}" if album_artist else "") + (f" · {album}" if album else "")),
                    Form(method="get", action="/library")(
                        Input(name="q", value=q, placeholder="Search title, artist, album…"),
                        *[Hidden(name=k, value=v) for k, v in scope.items() if k != "q"], Button("Search")),
                    Form(id="sel", action="/edit", method="get")(
                        Div(cls="actions")(
                            Button("Edit", type="submit"),
                            Button("Remove", hx_post="/batch/start", hx_vals='{"action": "remove"}',
                                   hx_include="#sel", hx_target="#batch", type="button",
                                   hx_confirm="Move the selected files to removed?"),
                            Button("Rescan library", hx_post="/batch/start",
                                   hx_vals='{"action": "scan", "root": "music"}', hx_target="#batch", type="button"),
                            A("Reorganise…", href=reorg), Spinner()),
                        FileTable(data["items"])),
                    Pager("/library?" + (urlencode(scope) + "&" if scope else ""), page, data["total"]),
                    Div(id="batch"), active="/library")

    @rt("/library/reorganise")
    async def reorganise(album_artist: str | None = None, album: str | None = None):
        p = await client.post("/library/reorganise/preview", {"album_artist": album_artist, "album": album})
        vals = {"action": "reorganise", "count": len(p["moves"]) + len(p["collisions"])}
        if album_artist:
            vals["album_artist"] = album_artist
        if album:
            vals["album"] = album
        import json
        return Page("Reorganise",
                    H1("Reorganise library"),
                    P(f"{len(p['moves'])} files will move. Nothing else changes."),
                    Ul(*[Li(m["from"], " → ", Strong(m["to"])) for m in p["moves"]]) if p["moves"] else None,
                    Div(P(Strong(f"{len(p['unplaceable'])} can't be placed (missing tags):")),
                        Ul(*[Li(u["path"], " — missing ", ", ".join(u["missing"])) for u in p["unplaceable"]]))
                    if p["unplaceable"] else None,
                    Div(P(Strong(f"{len(p['collisions'])} would land on a taken path (sent to Duplicates):")),
                        Ul(*[Li(c["path"], " → ", c["to"]) for c in p["collisions"]]))
                    if p["collisions"] else None,
                    Button("Confirm and reorganise", hx_post="/batch/start", hx_vals=json.dumps(vals),
                           hx_target="#batch", disabled=not (p["moves"] or p["collisions"])),
                    Div(id="batch"), active="/library")
