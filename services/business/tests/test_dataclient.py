import httpx
import pytest
import respx
from musicman_business.dataclient import DataClient
from musicman_common.errors import AppError
from musicman_common.requestid import set_request_id


@pytest.fixture
def dc():
    return DataClient("http://data")


@respx.mock
async def test_forwards_request_id(dc):
    route = respx.get("http://data/files/1").mock(return_value=httpx.Response(200, json={"id": 1}))
    set_request_id("rid-42")
    assert await dc.get_file(1) == {"id": 1}
    assert route.calls[0].request.headers["X-Request-ID"] == "rid-42"


@respx.mock
async def test_maps_data_error_kind(dc):
    respx.get("http://data/files/9").mock(return_value=httpx.Response(
        404, json={"error": {"kind": "not_found", "message": "File 9 not found", "detail": None, "request_id": "x"}}))
    with pytest.raises(AppError) as e:
        await dc.get_file(9)
    assert e.value.kind == "not_found" and e.value.status == 404 and e.value.detail["service"] == "data"


@respx.mock
async def test_unreachable_is_service_unavailable(dc):
    respx.get("http://data/files/1").mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(AppError) as e:
        await dc.get_file(1)
    assert e.value.kind == "service_unavailable" and e.value.status == 503
    assert e.value.detail == {"service": "data"}


@respx.mock
async def test_list_files_params(dc):
    route = respx.get("http://data/files").mock(return_value=httpx.Response(200, json={"items": [], "total": 0}))
    await dc.list_files(root="music", q="x", offset=100, limit=50)
    assert dict(route.calls[0].request.url.params) == {"root": "music", "q": "x", "offset": "100", "limit": "50"}
