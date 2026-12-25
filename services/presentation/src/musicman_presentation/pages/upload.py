from fasthtml.common import Button, Div, Form, Input, Li, Span, Strong, Ul

from ..components.layout import Spinner


def UploadForm():
    return Form(hx_post="/upload", hx_encoding="multipart/form-data", hx_target="#upload-result",
                enctype="multipart/form-data")(
        Input(type="file", name="files", multiple=True, accept="audio/*,.flac,.opus,.ogg,.m4a,.wma"),
        Button("Upload to incoming"), Spinner(), Div(id="upload-result"))


def register(rt, client):
    @rt("/upload", methods=["post"])
    async def upload(req):
        form = await req.form()
        # pass the spooled temp files through: httpx streams them, nothing is held whole in memory
        files = [("files", (f.filename, f.file, f.content_type or "application/octet-stream"))
                 for f in form.getlist("files") if getattr(f, "filename", None)]
        if not files:
            return Span("Choose at least one file.", cls="row-failed")
        out = await client.post("/upload", files=files)
        ok = [r for r in out["results"] if r["ok"]]
        return Div(Strong(f"{len(ok)} uploaded"), Ul(*[
            Li(Span("✓ " if r["ok"] else "✗ ", cls="row-ok" if r["ok"] else "row-failed"), r["path"],
               "" if r["ok"] else f": {r['error']['message']}") for r in out["results"]]),
                   Span(" Rescan or refresh to see them in the list.", cls="muted") if ok else None)
