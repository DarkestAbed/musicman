from fasthtml.common import A, Div, Li, Span, Strong, Table, Tbody, Td, Tr, Ul
from fasthtml.common import Progress as ProgressBar


def BatchProgress(token: str, total: int | None):
    return Div(id=f"batch-{token}", hx_ext="sse", sse_connect=f"/batch/stream/{token}", sse_close="done")(
        Div(progress_view(0, total), sse_swap="progress"),
        Table(Tbody(sse_swap="row", hx_swap="beforeend")),
        Div(sse_swap="summary"))


def progress_view(done: int, total: int | None):
    if total:
        return Div(Span(f"{done} of {total}"), ProgressBar(value=str(done), max=str(total)))
    return Div(Span(f"{done} done" if done else "Starting…"), ProgressBar())


def row_view(item: dict):
    ok = item.get("ok")
    msg = item.get("message") or ""
    if not ok and item.get("error", {}).get("request_id"):
        msg += f" (request {item['error']['request_id']})"
    return Tr(Td("✓" if ok else "✗", cls="row-ok" if ok else "row-failed"), Td(item.get("path") or ""), Td(msg))


def summary_view(summary: dict):
    failures = summary.get("failures") or []
    return Div(Strong(f"{summary.get('done', 0)} done, {summary.get('failed', 0)} failed"),
               " ", A("Refresh the list", href="javascript:location.reload()") if summary.get("done") else None,
               Ul(*[Li(f"{f.get('path') or f.get('file_id')}: {f.get('message')}") for f in failures])
               if failures else None)
