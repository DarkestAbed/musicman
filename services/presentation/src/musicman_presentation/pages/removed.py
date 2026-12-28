from fasthtml.common import H1, Button, Div, P, Span, Table, Tbody, Td, Th, Thead, Tr
from musicman_common.errors import AppError

from ..components.layout import Page
from .incoming import PAGE_SIZE, Pager


def RestoreButton(file_id: int):
    return Button("Restore", hx_post=f"/removed/{file_id}/restore", hx_target=f"#restore-{file_id}")


def register(rt, client):
    @rt("/removed")
    async def get(page: int = 1):
        data = await client.get("/files", root="removed", status="removed", offset=(page - 1) * PAGE_SIZE,
                                limit=PAGE_SIZE)
        rows = [Tr(Td((f.get("tags") or {}).get("title") or f["rel_path"]),
                   Td(f"{f.get('original_root')}/{f.get('original_rel_path')}"),
                   Td((f.get("updated_at") or "")[:16].replace("T", " "), cls="muted"),
                   Td(Div(id=f"restore-{f['id']}")(RestoreButton(f["id"]))))
                for f in data["items"]]
        return Page("Removed", H1("Removed"),
                    P("Removed files are kept here, never deleted. Restore puts a file back where it was.",
                      cls="muted"),
                    Table(Thead(Tr(Th("Title"), Th("Original location"), Th("Removed"), Th(""))), Tbody(*rows)),
                    Pager("/removed?", page, data["total"]), active="/removed")

    @rt("/removed/{file_id}/restore-button")
    async def restore_button(file_id: int):
        return RestoreButton(file_id)

    @rt("/removed/{file_id}/restore", methods=["post"])
    async def restore(file_id: int, on_conflict: str = ""):
        body = {"on_conflict": on_conflict} if on_conflict in ("rename", "replace") else None
        try:
            rec = await client.post(f"/files/{file_id}/restore", body)
        except AppError as exc:
            if exc.kind != "restore_conflict":
                raise
            return ConflictChoice(file_id, exc.message, exc.detail or {})
        return Span(f"Restored to {rec['root']}/{rec['rel_path']}", cls="row-ok")


def ConflictChoice(file_id: int, message: str, detail: dict):
    """Something else now sits at the original path: keep both, replace it (it goes to removed), or cancel."""
    target = f"#restore-{file_id}"
    return Div(cls="warning")(
        P(message),
        Div(cls="actions")(
            Button(f"Restore as {detail.get('rename_to', 'a new name')}",
                   hx_post=f"/removed/{file_id}/restore?on_conflict=rename", hx_target=target),
            Button("Replace it (the other file goes to removed)",
                   hx_post=f"/removed/{file_id}/restore?on_conflict=replace", hx_target=target),
            Button("Cancel", hx_get=f"/removed/{file_id}/restore-button", hx_target=target)))
