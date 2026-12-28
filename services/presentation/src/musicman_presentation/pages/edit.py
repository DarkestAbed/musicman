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
from ..components.tagform import FIELDS, MB_FIELDS, best_suggestion_values, fields_from_form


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
    for name, label in [*FIELDS, *MB_FIELDS]:
        cur, sug = current.get(name), suggested.get(name)
        value = sug if sug not in (None, "") else cur
        rows.append(Tr(cls="changed" if sug not in (None, "") and sug != cur else "")(
            Th(Label(label, fr=name)), Td(str(cur) if cur is not None else "", cls="muted"),
            Td(str(sug) if sug is not None else ""),
            Td(Input(name=name, id=name, value="" if value is None else str(value)))))
    online = next((s for s in sugs if s["source"] in ("musicbrainz", "acoustid")), None)
    picker = None
    cands = (online or {}).get("candidates") or []
    if cands and cands[0].get("id"):
        group = next((c.get("file_ids") for c in cands if c.get("file_ids")), None) or [rec["id"]]
        picker = Form(hx_post="/edit/apply-release", hx_trigger="change")(
            H3("Album match"), Small(f" applies to all {len(group)} files of this album", cls="muted"),
            Hidden(name="ids", value=",".join(str(i) for i in group)),
            *[Div(Label(Input(type="radio", name="release_id", value=c["id"], checked=c.get("selected")),
                        f" {c.get('title')} — {c.get('artist')} ({c.get('date') or '?'})",
                        Small(f" score {c.get('score')}", cls="muted"))) for c in cands])
    elif len(cands) > 1:
        chosen = next((i for i, c in enumerate(cands) if c.get("selected")), 0)
        picker = Form(hx_post=f"/edit/{rec['id']}/pick", hx_trigger="change")(
            H3("Track match"), Hidden(name="suggestion_id", value=str(online["id"])),
            *[Div(Label(Input(type="radio", name="index", value=str(i), checked=i == chosen),
                        " {artist} — {title} ({album})".format(**{"artist": "?", "title": "?", "album": "?",
                                                                 **c.get("fields", {})}),
                        Small(f" score {c.get('score')}", cls="muted"))) for i, c in enumerate(cands)])
    cover = None
    cover_sug = next((s for s in sugs if (s.get("fields") or {}).get("cover_url")), None)
    if cover_sug:
        cover = Div(Img(src=cover_sug["fields"]["cover_url"], width="160", alt="Suggested cover"),
                    Label(Input(type="checkbox", name="use_cover", value=str(cover_sug["id"]),
                                checked=not rec["info"].get("has_cover")), " Embed this cover"))
    if view.get("taggable") is False:
        return Div(P(Strong(rec["rel_path"]), " · ", quality_label(rec.get("info")), " · ", rec["root"],
                     cls="muted"),
                   Div(cls="warning")(P("This is a raw AAC file, which can't hold tags. Convert it to .m4a "
                                        "(same audio, no re-encoding: ffmpeg -i in.aac -c copy out.m4a), "
                                        "put that in incoming and scan again.")))
    form = Form(hx_post=f"/edit/{rec['id']}/save", hx_target="#result")(
        Table(Thead(Tr(Th("Field"), Th("Current"), Th("Suggested"), Th("Save as"))), Tbody(*rows)),
        Label(Input(type="checkbox", name="compilation", checked=current.get("compilation")), " Compilation"),
        cover, Div(cls="actions")(Button("Save tags"), Spinner()))
    return Div(P(Strong(rec["rel_path"]), " · ", quality_label(rec.get("info")), " · ", rec["root"],
                 cls="muted"), picker, form, Div(id="result"))


REVIEW = ("artist", "title", "album", "track_no")


def _summary(values: dict) -> str:
    return " · ".join(str(values.get(k)) for k in REVIEW if values.get(k) not in (None, "")) or "—"


def batch_review(views: list[dict]):
    """Each file's current tags next to what the suggestions would make them."""
    rows, pending = [], False
    for v in views:
        sug = best_suggestion_values(v["suggestions"])
        pending = pending or bool(v["suggestions"])
        after = {**v["current"], **sug}
        rows.append(Tr(cls="changed" if sug else "")(
            Td(A(v["file"]["rel_path"], href=f"/edit?ids={v['file']['id']}")), Td(_summary(v["current"]),
            cls="muted"), Td(_summary(after) if sug else "no suggestion")))
    accept = Form(hx_post="/batch/start", hx_target="#batch")(
        *[Hidden(name="ids", value=str(v["file"]["id"])) for v in views if v["suggestions"]],
        Hidden(name="action", value="accept"), Button("Accept all suggestions")) if pending else None
    return Div(H3("Review suggestions"),
               Table(Thead(Tr(Th("File"), Th("Now"), Th("After accepting"))), Tbody(*rows)), accept)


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
        views = [await client.get(f"/files/{i}/edit") for i in ids]
        records = [v["file"] | {"tags": v["current"]} for v in views]
        return Page("Edit", H1("Edit tags"), batch_review(views), *batch_view(records))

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
        fields = fields_from_form(form, base)
        accepted = [s["id"] for s in (view or {}).get("suggestions", [])]
        cover = form.get("use_cover")
        out = await client.put(f"/files/{file_id}/tags", {"fields": fields, "accepted_suggestion_ids": accepted,
                                                           "cover_from": f"suggestion:{cover}" if cover else None})
        return Span(f"Saved. File is at {out['root']}/{out['rel_path']}", cls="row-ok")

    @rt("/edit/{file_id}/pick", methods=["post"])
    async def pick(file_id: int, req):
        form = await req.form()
        await client.post("/enrich/pick", {"suggestion_id": int(form.get("suggestion_id") or 0),
                                           "index": int(form.get("index") or 0)})
        return HTMLResponse("", headers={"HX-Refresh": "true"})

    @rt("/edit/apply-release", methods=["post"])
    async def apply_release(req):
        form = await req.form()
        ids = [int(x) for v in form.getlist("ids") for x in v.split(",") if x.strip().isdigit()]
        await client.post("/enrich/apply-release", {"file_ids": ids, "release_id": form.get("release_id")})
        return HTMLResponse("", headers={"HX-Refresh": "true"})
