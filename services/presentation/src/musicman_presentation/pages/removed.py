from fasthtml.common import H1, Button, Div, P, Span, Table, Tbody, Td, Th, Thead, Tr

from ..components.layout import Page
from .incoming import PAGE_SIZE, Pager


def register(rt, client):
    @rt("/removed")
    async def get(page: int = 1):
        data = await client.get("/files", root="removed", status="removed", offset=(page - 1) * PAGE_SIZE,
                                limit=PAGE_SIZE)
        rows = [Tr(Td((f.get("tags") or {}).get("title") or f["rel_path"]),
                   Td(f"{f.get('original_root')}/{f.get('original_rel_path')}"),
                   Td((f.get("updated_at") or "")[:16].replace("T", " "), cls="muted"),
                   Td(Div(id=f"restore-{f['id']}")(
                       Button("Restore", hx_post=f"/removed/{f['id']}/restore", hx_target=f"#restore-{f['id']}"))))
                for f in data["items"]]
        return Page("Removed", H1("Removed"),
                    P("Removed files are kept here, never deleted. Restore puts a file back where it was.",
                      cls="muted"),
                    Table(Thead(Tr(Th("Title"), Th("Original location"), Th("Removed"), Th(""))), Tbody(*rows)),
                    Pager("/removed?", page, data["total"]), active="/removed")

    @rt("/removed/{file_id}/restore", methods=["post"])
    async def restore(file_id: int):
        rec = await client.post(f"/files/{file_id}/restore")
        return Span(f"Restored to {rec['root']}/{rec['rel_path']}", cls="row-ok")
