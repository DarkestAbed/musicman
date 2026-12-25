from fasthtml.common import Div, P, Small, Strong


def ErrorBanner(err: dict):
    rid = err.get("request_id")
    return Div(cls="error-banner", role="alert")(
        Strong(err.get("message") or "Something went wrong"),
        Small(f" Request ID: {rid}") if rid else None)


def ServiceDown(service: str):
    return Div(cls="error-banner service-down", role="alert")(
        Strong(f"The {service} service is unreachable."),
        P("musicman can't reach one of its services. Check `docker compose ps` and the logs."))
