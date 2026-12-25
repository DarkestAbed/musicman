from fasthtml.common import H1, H3, Button, Div, Form, Input, Label, P, Small, Span, Strong

from musicman_common.errors import AppError

from ..components.layout import Page, Spinner


def member_card(m: dict):
    f = m["file"]
    t = f.get("tags") or {}
    return Div(cls="card")(
        Label(Input(type="radio", name="winner_id", value=str(m["file_id"]), checked=m["suggested_winner"]),
              Strong(" Keep this one")),
        P(Strong(m.get("label") or ""), " · ", f"{m.get('duration', 0):.0f} s"),
        P(f"{t.get('artist', '')} – {t.get('title', '')}", Small(f" ({t.get('album', '')})")),
        P(Small(f"{f['root']}/{f['rel_path']}", cls="muted")),
        P(Small(f"Tag fields filled: {m.get('completeness', 0)}")),
        P(Small("If kept, copies: " + ", ".join(m["merge_preview"]))) if m.get("merge_preview") else None,
        Span("exact copy", cls="badge") if m.get("exact_copy") else None,
        Span("missing on disk", cls="badge missing") if m.get("missing") else None)


def group_view(g: dict):
    winner = next((m for m in g["members"] if m["suggested_winner"]), None)
    return Div(id=f"group-{g['id']}", style="margin-bottom:1.5rem")(
        H3(f"Group {g['id']}"),
        P("Suggested: ", Strong(winner["reason"])) if winner and winner.get("reason") else None,
        Form(hx_post=f"/duplicates/{g['id']}/resolve", hx_target=f"#group-{g['id']}", hx_swap="outerHTML")(
            Div(cls="cards")(*[member_card(m) for m in g["members"]]),
            Label(Input(type="checkbox", name="apply_merge", value="1", checked=True),
                  " Copy missing tags and cover into the kept file"),
            Div(cls="actions")(Button("Resolve"), Spinner()),
            P(Small("The other files go to removed; nothing is deleted.", cls="muted"))))


def register(rt, client):
    @rt("/duplicates")
    async def get():
        groups = await client.get("/duplicates")
        body = [group_view(g) for g in groups] or [P("No duplicates waiting.")]
        return Page("Duplicates", H1("Duplicates"),
                    Button("Find duplicates in incoming", hx_post="/batch/start", hx_vals='{"action": "detect"}',
                           hx_target="#batch"), Div(id="batch"), *body, active="/duplicates")

    @rt("/duplicates/{gid}/resolve", methods=["post"])
    async def resolve(gid: int, req):
        form = await req.form()
        if not str(form.get("winner_id") or "").isdigit():
            raise AppError("invalid_request", "Choose which file to keep first.", 400)
        rec = await client.post(f"/duplicates/{gid}/resolve",
                                {"winner_id": int(form.get("winner_id")), "apply_merge": bool(form.get("apply_merge"))})
        return Div(P(Span("Resolved. ", cls="row-ok"), f"Kept {rec['root']}/{rec['rel_path']}."))
