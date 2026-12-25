from urllib.parse import urlencode

from fasthtml.common import H1, Button, Form, Input, Option, Select, Small, Table, Tbody, Td, Th, Thead, Tr

from ..components.layout import Page
from .incoming import PAGE_SIZE, Pager

ACTIONS = ["", "move_to_library", "remove", "restore", "tag_write", "move", "reorganise", "copy", "fs_move",
           "upload", "duplicate_resolved"]


def register(rt, client):
    @rt("/activity")
    async def get(action: str = "", outcome: str = "", page: int = 1):
        data = await client.get("/activity", action=action or None, outcome=outcome or None,
                                offset=(page - 1) * PAGE_SIZE, limit=PAGE_SIZE)
        rows = [Tr(Td((a.get("ts") or "")[:19].replace("T", " "), cls="muted"), Td(a["action"]),
                   Td(a["outcome"], cls="row-ok" if a["outcome"] == "ok" else "row-failed"),
                   Td(a.get("src") or ""), Td(a.get("dst") or ""), Td(a.get("error") or ""),
                   Td(Small(a.get("request_id") or "", cls="muted"))) for a in data["items"]]
        filters = {k: v for k, v in (("action", action), ("outcome", outcome)) if v}
        return Page("Activity", H1("Activity"),
                    Form(method="get", action="/activity")(
                        Select(name="action")(*[Option(x or "All actions", value=x, selected=x == action)
                                                for x in ACTIONS]),
                        Select(name="outcome")(*[Option(x or "Any outcome", value=x, selected=x == outcome)
                                                 for x in ("", "ok", "failed")]),
                        Input(type="hidden", name="page", value="1"), Button("Filter")),
                    Table(Thead(Tr(Th("When"), Th("Action"), Th("Outcome"), Th("From"), Th("To"), Th("Error"),
                                   Th("Request ID"))), Tbody(*rows)),
                    Pager("/activity?" + (urlencode(filters) + "&" if filters else ""), page, data["total"]),
                    active="/activity")
