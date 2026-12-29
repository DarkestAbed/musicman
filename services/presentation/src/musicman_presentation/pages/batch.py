"""Starting a batch: one place mapping GUI actions onto business batch endpoints."""
from fasthtml.common import Button, Div, Form, Hidden, P

from ..components.errors import ErrorBanner
from ..components.progress import BatchProgress
from ..sse import remember

LARGE_ENRICH = 50


def _body(action: str, form) -> tuple[str, dict, int | None] | None:
    ids = [int(i) for i in form.getlist("ids") if str(i).isdigit()]
    if action == "scan":
        # a rescan the owner asked for is history even when it finds nothing; the scan on opening Incoming isn't
        manual = "?manual=true" if form.get("manual") else ""
        return f"/scan/{form.get('root', 'incoming')}{manual}", {}, None
    if action == "detect":
        return "/duplicates/detect", {}, None
    if action == "reorganise":
        return "/library/reorganise", {"album_artist": form.get("album_artist") or None,
                                       "album": form.get("album") or None}, int(form.get("count") or 0) or None
    if action == "copy-library":
        from .copy import is_empty, selection_from_form
        sel = selection_from_form(form)
        return None if is_empty(sel) else ("/library/copy", {"selection": sel, "dest_root": form.get("dest_root"),
                                                             "dest_path": form.get("dest_path", "")},
                                           int(form.get("count") or 0) or None)
    if action == "fs-move":
        items = [dict(zip(("root", "path"), s.split("|", 1), strict=True)) for s in form.getlist("items")
                 if "|" in s]
        return ("/fs/move/batch", {"items": items, "to_root": form.get("to_root"),
                                   "to_path": form.get("to_path", "")}, None) if items else None
    if action == "copy":
        items = [dict(zip(("root", "path"), s.split("|", 1), strict=True)) for s in form.getlist("items")
                 if "|" in s]
        return ("/fs/copy", {"items": items, "to_root": form.get("to_root"), "to_path": form.get("to_path", "")},
                len(items)) if items else None
    if not ids:
        return None
    if action == "tagset":
        from ..components.tagform import parse_value
        values = {k[4:]: parse_value(k[4:], v) for k, v in form.items() if k.startswith("set_") and str(v).strip()}
        return ("/files/tags/batch", {"file_ids": ids, "set": values}, len(ids)) if values else None
    paths = {"enrich": "/enrich", "move": "/library/move", "remove": "/files/remove",
             "accept": "/files/tags/accept"}
    if action not in paths:
        return None
    return paths[action], {"file_ids": ids}, len(ids)


def register(rt, client):
    @rt("/batch/start", methods=["post"])
    async def start(req):
        form = await req.form()
        action = form.get("action", "")
        job = _body(action, form)
        if job is None:
            return ErrorBanner({"message": "Select at least one file first."})
        path, body, total = job
        if action == "enrich" and total and total > LARGE_ENRICH and not form.get("confirm"):
            hidden = [Hidden(name="ids", value=str(i)) for i in body["file_ids"]]
            return Div(cls="warning")(
                P(f"You selected {total} files. MusicBrainz allows one request per second, so this may take "
                  f"a few minutes. Keep this tab open while it runs."),
                Form(hx_post="/batch/start", hx_target="#batch")(
                    *hidden, Hidden(name="action", value="enrich"), Hidden(name="confirm", value="1"),
                    Button("Continue")))
        return BatchProgress(remember(path, body, total), total)

    @rt("/batch/stream/{token}")
    async def stream(token: str):
        from fasthtml.common import EventStream

        from ..sse import relay
        return EventStream(relay(client, token))
