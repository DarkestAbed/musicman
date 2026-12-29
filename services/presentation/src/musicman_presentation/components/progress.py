from fasthtml.common import A, Div, Li, P, Span, Strong, Table, Tbody, Td, Tr, Ul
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


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _headline(summary: dict) -> str:
    if "copied" not in summary:
        return f"{summary.get('done', 0)} done, {summary.get('failed', 0)} failed"
    older = summary.get("older") or []
    parts = [f"{summary['copied']} copied", f"{summary.get('skipped', 0)} already there"]
    if older:
        parts.append(f"{_plural(len(older), 'older version')} on the drive")
    return ", ".join(parts) + f", {summary.get('failed', 0)} failed"


def summary_view(summary: dict):
    failures = summary.get("failures") or []
    older = summary.get("older") or []
    return Div(Strong(_headline(summary)),
               " ", A("Refresh the list", href="javascript:location.reload()") if summary.get("done") else None,
               Ul(*[Li(f"{f.get('path') or f.get('file_id')}: {f.get('message')}") for f in failures])
               if failures else None,
               Div(P("Older versions left on the drive, not replaced. Delete them on the device, then copy "
                     "again:"), Ul(*[Li(rel) for rel in older])) if older else None)
