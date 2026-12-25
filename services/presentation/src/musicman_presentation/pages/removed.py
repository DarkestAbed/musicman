from fasthtml.common import Span


def register(rt, client):
    @rt("/removed/{file_id}/restore", methods=["post"])
    async def restore(file_id: int):
        rec = await client.post(f"/files/{file_id}/restore")
        return Span(f"Restored to {rec['root']}/{rec['rel_path']}", cls="row-ok")
