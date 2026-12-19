"""Public webhook controls, including side effects and confidential fields."""

import json

import httpx
import pytest

from avatcado import AsyncAvatcado, Avatcado, AvatcadoError, ValidationError
from tests.conftest import MOCK_API_KEY

ID = "00000000-0000-4000-8000-000000000001"
URL = "https://example.test/receive?token=private"
DATE = "2026-01-15T12:00:00.000Z"
PATH = "/v1/webhooks"
DELIVERY = {
    "id": ID,
    "event_type": "test",
    "url": URL,
    "success": False,
    "response_status": None,
    "duration_ms": None,
    "attempt_number": 2,
    "created_at": DATE,
}
CONFIG = {"url": URL, "signing_secret": "whsec_private", "enabled": False, "created_at": DATE}
DETAIL = {
    **DELIVERY,
    "request_payload": {"customer": "private customer"},
    "request_headers": {"X-Avatcado-Signature": "sha256=private"},
    "response_body": "private reply",
}
ATTEMPT = {"success": False, "status_code": None, "duration_ms": 10000}

CONTROLS = [
    ("GET", "/config", "get_config", (), {}, CONFIG),
    ("PUT", "/config", "set_config", (URL,), {}, CONFIG),
    ("PUT", "/config", "set_config", (URL,), {"enabled": False}, CONFIG),
    ("PUT", "/config", "set_config", (URL,), {"enabled": True}, CONFIG),
    ("DELETE", "/config", "delete_config", (), {}, {"deleted": True}),
    ("POST", "/test", "test", (), {}, ATTEMPT),
    ("GET", "/deliveries", "list_deliveries", (), {}, {"deliveries": [], "has_more": False}),
    (
        "GET",
        "/deliveries",
        "list_deliveries",
        (),
        {"limit": 1, "cursor": ID, "status": "failed"},
        {"deliveries": [DELIVERY], "has_more": True},
    ),
    ("GET", "/deliveries/" + ID, "get_delivery", (ID,), {}, DETAIL),
    ("POST", "/deliveries/" + ID + "/replay", "replay_delivery", (ID,), {}, ATTEMPT),
]


@pytest.mark.parametrize("method,path,name,args,options,data", CONTROLS)
async def test_controls_match_in_both_clients(method, path, name, args, options, data):
    seen = []

    def respond(request):
        assert request.method == method
        assert request.url.path == PATH + path
        assert request.headers["Authorization"] == f"Bearer {MOCK_API_KEY}"
        assert request.headers["X-Request-Id"] == "trace-controls"
        if method == "PUT":
            assert request.headers["Content-Type"] == "application/json"
            assert json.loads(request.content) == {"url": URL, **options}
        else:
            assert request.content == b""
            assert dict(request.url.params) == {k: str(v) for k, v in options.items()}
        seen.append(request)
        return httpx.Response(
            200,
            json={"data": {**data, "unknown": 77}, "meta": {"request_id": "trace-controls"}},
            headers={"X-Burst-Remaining": "7"},
        )

    with Avatcado(MOCK_API_KEY, transport=httpx.MockTransport(respond)) as client:
        sync = getattr(client.webhooks, name)(*args, **options, request_id="trace-controls")
    async with AsyncAvatcado(MOCK_API_KEY, transport=httpx.MockTransport(respond)) as other:
        asynchronous = await getattr(other.webhooks, name)(
            *args, **options, request_id="trace-controls"
        )
    assert sync == asynchronous
    assert len(seen) == 2
    assert sync.meta.request_id == "trace-controls"
    assert not hasattr(sync.meta, "source")
    assert sync.rate_limit.burst_remaining == 7
    assert sync.raw["data"]["unknown"] == 77
    assert "private" not in repr(sync)
    for key, expected in data.items():
        actual = getattr(sync.data, key)
        if key == "deliveries" and expected:
            assert actual[0].id == ID
            assert actual[0].duration_ms is None
            assert not hasattr(actual[0], "request_payload")
        else:
            assert actual == expected


@pytest.mark.parametrize("method,path,name,args,options,data", CONTROLS)
async def test_rejects_malformed_control_response(method, path, name, args, options, data):
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"data": {}, "meta": {"request_id": "x"}})
    )
    async with AsyncAvatcado(MOCK_API_KEY, transport=transport) as client:
        with pytest.raises(AvatcadoError) as failed:
            await getattr(client.webhooks, name)(*args, **options)
    assert failed.value.code == "parse_error"


@pytest.mark.parametrize(
    "operation",
    [
        lambda c: c.webhooks.get_delivery("."),
        lambda c: c.webhooks.replay_delivery("../config"),
        lambda c: c.webhooks.set_config("http://insecure.example"),
        lambda c: c.webhooks.set_config(URL, enabled="no"),
        lambda c: c.webhooks.list_deliveries(status="pending"),
        lambda c: c.webhooks.list_deliveries(limit=0),
        lambda c: c.webhooks.list_deliveries(limit=51),
        lambda c: c.webhooks.list_deliveries(limit=True),
        lambda c: c.webhooks.list_deliveries(cursor="not-a-uuid"),
    ],
)
def test_invalid_arguments_never_reach_transport(operation):
    with Avatcado(
        MOCK_API_KEY, transport=httpx.MockTransport(lambda req: pytest.fail("unexpected call"))
    ) as client:
        with pytest.raises(ValidationError):
            operation(client)


@pytest.mark.parametrize(
    "operation",
    [
        lambda c: c.async_vat.validate("DE111111111"),
        lambda c: c.async_vat.validate_batch(["DE111111111"]),
        lambda c: c.webhooks.test(),
        lambda c: c.webhooks.replay_delivery(ID),
        lambda c: c.webhooks.set_config(URL),
        lambda c: c.webhooks.delete_config(),
    ],
)
@pytest.mark.parametrize("failure", [503, 502, 504, 429, "timeout", "network"])
async def test_never_retries_ambiguous_writes(operation, failure):
    seen = []

    def respond(request):
        seen.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("read")
        if failure == "network":
            raise httpx.ConnectError("network")
        return httpx.Response(failure, headers={"Retry-After": "0"})

    async with AsyncAvatcado(
        MOCK_API_KEY, max_retries=2, transport=httpx.MockTransport(respond)
    ) as client:
        with pytest.raises(AvatcadoError):
            await operation(client)
    assert len(seen) == 1
