from fasthtml.common import (
    H1,
    H3,
    A,
    Button,
    Div,
    Form,
    Hidden,
    Img,
    Input,
    Label,
    P,
    Small,
    Span,
    Strong,
    Table,
    Tbody,
    Td,
    Th,
    Thead,
    Tr,
)
from starlette.responses import HTMLResponse

from ..components.layout import Page, Spinner
from ..components.tables import quality_label
from ..components.tagform import FIELDS, best_suggestion_values, fields_from_form


def _ids(req) -> list[int]:
    raw = req.query_params.getlist("ids")
    out = []
    for v in raw:
        out += [int(x) for x in v.split(",") if x.strip().isdigit()]
    return out


def single_view(view: dict):
    rec, current, sugs = view["file"], view["current"], view["suggestions"]
    suggested = best_suggestion_values(sugs)
    rows = []
    for name, label in FIELDS:
        cur, sug = current.get(name), suggested.get(name)
        value = sug if sug not in (None, "") else cur
        rows.append(Tr(cls="changed" if sug not in (None, "") and sug != cur else "")(
            Th(Label(label, fr=name)), Td(str(cur) if cur is not None else "", cls="muted"),
            Td(str(sug) if sug is not None else ""),
            Td(Input(name=name, id=name, value="" if value is None else str(value)))))
    online = next((s for s in sugs if s["source"] in ("musicbrainz", "acoustid")), None)
    picker = None
    if online and online.get("candidates") and online["candidates"][0].get("id"):
        picker = Form(hx_post="/edit/apply-release", hx_trigger="change")(
            H3("Album match"), Hidden(name="ids", value=str(rec["id"])),
            *[Div(Label(Input(type="radio", name="release_id", value=c["id"], checked=c.get("selected")),
                        f" {c.get('title')} — {c.get('artist')} ({c.get('date') or '?'})",
                        Small(f" score {c.get('score')}", cls="muted"))) for c in online["candidates"]])
    cover = None
    cover_sug = next((s for s in sugs if (s.get("fields") or {}).get("cover_url")), None)
    if cover_sug:
        cover = Div(Img(src=cover_sug["fields"]["cover_url"], width="160", alt="Suggested cover"),
                    Label(Input(type="checkbox", name="use_cover", value=str(cover_sug["id"]),
                                checked=not rec["info"].get("has_cover")), " Embed this cover"))
    form = Form(hx_post=f"/edit/{rec['id']}/save", hx_target="#result")(
        Table(Thead(Tr(Th("Field"), Th("Current"), Th("Suggested"), Th("Save as"))), Tbody(*rows)),
        Label(Input(type="checkbox", name="compilation", checked=current.get("compilation")), " Compilation"),
        cover, Div(cls="actions")(Button("Save tags"), Spinner()))
    return Div(P(Strong(rec["rel_path"]), " · ", quality_label(rec.get("info")), " · ", rec["root"],
                 cls="muted"), picker, form, Div(id="result"))


def batch_view(records: list[dict]):
    rows = []
    for name, label in FIELDS:
        values = {str((r.get("tags") or {}).get(name)) for r in records if (r.get("tags") or {}).get(name)}
        hint = "(mixed)" if len(values) > 1 else (next(iter(values)) if values else "")
        rows.append(Tr(Th(Label(label)), Td(Input(name=f"set_{name}", placeholder=hint))))
    return Form(hx_post="/batch/start", hx_target="#batch")(
        P(f"{len(records)} files selected. Fill in only the fields to set on all of them."),
        *[Hidden(name="ids", value=str(r["id"])) for r in records], Hidden(name="action", value="tagset"),
        Table(Tbody(*rows)), Div(cls="actions")(Button("Set for all"))), Div(id="batch")


def register(rt, client):
    @rt("/edit")
    async def get(req):
        ids = _ids(req)
        if not ids:
            return Page("Edit", H1("Edit"), P("No files selected. ", A("Back to Incoming", href="/incoming")))
        if len(ids) == 1:
            view = await client.get(f"/files/{ids[0]}/edit")
            return Page("Edit", H1("Edit tags"), single_view(view))
        records = [await client.get(f"/files/{i}") for i in ids]
        return Page("Edit", H1("Edit tags"), *batch_view(records))

    @rt("/edit/{file_id}/save", methods=["post"])
    async def save(file_id: int, req):
        form = await req.form()
        rec = await client.get(f"/files/{file_id}")
        view = await client.get(f"/files/{file_id}/edit") if rec["root"] != "music" or form.get("confirm") \
            else None
        if rec["root"] == "music" and not form.get("confirm"):
            fields = fields_from_form(form, rec.get("tags") or {})
            preview = await client.post("/files/preview-path", {"file_id": file_id, "fields": fields})
            if preview["missing"]:
                return Div(cls="error-banner")("Can't save: missing " + ", ".join(preview["missing"]))
            if preview["new_path"]:
                return Div(cls="warning")(
                    P("Will move to: ", Strong(preview["new_path"])),
                    Form(hx_post=f"/edit/{file_id}/save", hx_target="#result")(
                        *[Hidden(name=k, value=v) for k, v in form.multi_items()], Hidden(name="confirm", value="1"),
                        Button("Confirm and save")))
            view = await client.get(f"/files/{file_id}/edit")
        base = (view or {}).get("current") or rec.get("tags") or {}
        online = best_suggestion_values([s for s in (view or {}).get("suggestions", [])
                                         if s["source"] in ("musicbrainz", "acoustid")])
        fields = fields_from_form(form, base | {k: v for k, v in online.items() if k.startswith("mb_")})
        accepted = [s["id"] for s in (view or {}).get("suggestions", [])]
        cover = form.get("use_cover")
        out = await client.put(f"/files/{file_id}/tags", {"fields": fields, "accepted_suggestion_ids": accepted,
                                                           "cover_from": f"suggestion:{cover}" if cover else None})
        return Span(f"Saved. File is at {out['root']}/{out['rel_path']}", cls="row-ok")

    @rt("/edit/apply-release", methods=["post"])
    async def apply_release(req):
        form = await req.form()
        ids = [int(x) for v in form.getlist("ids") for x in v.split(",") if x.strip().isdigit()]
        await client.post("/enrich/apply-release", {"file_ids": ids, "release_id": form.get("release_id")})
        return HTMLResponse("", headers={"HX-Refresh": "true"})
