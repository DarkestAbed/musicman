from fasthtml.common import A, Div, Header, Li, Main, Meta, Nav, Script, Style, Title, Ul

NAV = [("/incoming", "Incoming"), ("/duplicates", "Duplicates"), ("/library", "Library"), ("/files", "Files"),
       ("/removed", "Removed"), ("/activity", "Activity")]

CSS = """
:root { font-family: system-ui, sans-serif; color-scheme: light dark; }
body { margin: 0; }
header { padding: .6rem 1rem; border-bottom: 1px solid #8884; display: flex; gap: 1.5rem; align-items: center; }
header ul { display: flex; gap: 1rem; list-style: none; margin: 0; padding: 0; }
header a { text-decoration: none; }
header a.active { font-weight: 700; text-decoration: underline; }
main { padding: 1rem; max-width: 1300px; margin: auto; }
table { border-collapse: collapse; width: 100%; font-size: .92rem; }
th, td { text-align: left; padding: .3rem .5rem; border-bottom: 1px solid #8883; vertical-align: top; }
.error-banner { background: #b0002033; border: 1px solid #b00020; padding: .6rem .8rem; margin: .5rem 0;
  border-radius: 6px; }
.warning { background: #c9800033; border: 1px solid #c98000; padding: .6rem .8rem; border-radius: 6px; }
.badge { font-size: .75rem; padding: .1rem .4rem; border-radius: 4px; background: #8883; }
.badge.duplicate, .badge.error, .badge.missing { background: #b0002055; }
.badge.ready, .badge.library { background: #2a8a3a55; }
.small { font-size: .8rem; }
.actions .current { font-weight: 600; }
.badge.needs_review { background: #c8900055; }
.actions { display: flex; gap: .5rem; flex-wrap: wrap; margin: .6rem 0; }
.row-ok { color: #2a8a3a; } .row-failed { color: #b00020; }
.htmx-indicator { display: none; } .htmx-request .htmx-indicator, .htmx-request.htmx-indicator { display: inline; }
.cards { display: flex; gap: 1rem; flex-wrap: wrap; } .card { border: 1px solid #8885; border-radius: 8px;
  padding: .6rem .8rem; min-width: 260px; }
.muted { opacity: .7; } .changed { background: #c9800022; }
progress { width: 100%; }
"""

# htmx doesn't swap 4xx/5xx answers or report lost connections by itself: show them in the banner area.
ERRORS_JS = """
function mmShowError(html, text) {
  const el = document.getElementById("errors");
  if (!el) return;
  if (html) { el.innerHTML = html; return; }
  el.innerHTML = '<div class="error-banner" role="alert"><strong></strong></div>';
  el.querySelector("strong").textContent = text;
}
document.addEventListener("htmx:responseError", (e) => {
  const body = e.detail.xhr.responseText || "";
  if (body.includes("error-banner")) mmShowError(body, null);
  else mmShowError(null, "The server answered " + e.detail.xhr.status + ". Check the logs.");
});
document.addEventListener("htmx:sendError", () => {
  mmShowError(null, "Couldn't reach musicman. Is the server running and are you on the home network?");
});
"""

# htmx and its SSE extension are served from /static: the GUI must not need internet access
HEADERS = (Meta(charset="utf-8"), Meta(name="viewport", content="width=device-width, initial-scale=1"),
           Script(src="/static/htmx.min.js"), Script(src="/static/sse.js"), Script(ERRORS_JS), Style(CSS))


def Spinner():
    return Div("Working…", cls="htmx-indicator spinner")


def Page(title: str, *content, active: str = ""):
    nav = Nav(Ul(*[Li(A(label, href=href, cls="active" if href == active else "")) for href, label in NAV]))
    return (Title(f"{title} · musicman"),
            Header(A("musicman", href="/", style="font-weight:700"), nav),
            Main(Div(id="errors"), *content))
