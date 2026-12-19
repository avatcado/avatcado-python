"""Client lifecycle, cancellation, retry budgets and confidential diagnostics."""

from __future__ import annotations

import asyncio
import logging
from threading import Event

import httpx
import pytest
import respx

from avatcado import AsyncAvatcado, Avatcado, AvatcadoError, RateLimitError, ValidationError
from tests.conftest import BASE_URL, MOCK_API_KEY, VALID_RESPONSE

PRIVATE = "NL123456789B01"
SECRET = "whsec_local_fixture"
SIGNATURE = "sha256=" + "a" * 64
MARKERS = (MOCK_API_KEY, PRIVATE, "Test BV", SECRET, SIGNATURE)
ECHO = " ".join(MARKERS)


class _TrackedTransport(httpx.MockTransport):
    closes = 0

    def close(self):
        self.closes += 1

    async def aclose(self):
        self.closes += 1


def test_injected_transport_and_logs(caplog):
    seen = []

    def respond(request):
        seen.append(request)
        return httpx.Response(200, json=VALID_RESPONSE)

    transport = _TrackedTransport(respond)
    with caplog.at_level(logging.DEBUG), Avatcado(MOCK_API_KEY, transport=transport) as client:
        response = client.vat.validate(PRIVATE, request_id="trace-42")
        assert response.meta.request_id == "req_abc123"
        assert response.data.company.name == "Test BV"
    client.close()
    assert transport.closes == 1
    assert str(seen[0].url) == BASE_URL + "/v1/validate?vat_number=" + PRIVATE
    assert seen[0].headers["Authorization"] == "Bearer " + MOCK_API_KEY
    assert seen[0].headers["X-Request-Id"] == "trace-42"
    for marker in MARKERS:
        assert marker not in caplog.text + repr(client._config) + repr(response)


@respx.mock(base_url=BASE_URL)
def test_builtin_transport_logs_hide_query(caplog, respx_mock):
    route = respx_mock.get("/v1/validate").respond(json=VALID_RESPONSE)
    with caplog.at_level(logging.INFO), Avatcado(MOCK_API_KEY) as client:
        client.vat.validate(PRIVATE, requester_vat_number="DE111111111")
    assert route.calls.last.request.url.params["vat_number"] == PRIVATE
    assert PRIVATE not in caplog.text
    assert "DE111111111" not in caplog.text


@pytest.mark.parametrize("status", [301, 302, 307, 308])
async def test_redirect_never_followed_or_interpreted_as_success(status):
    def redirect(request):
        return httpx.Response(status, json=VALID_RESPONSE, headers={"Location": BASE_URL})

    transport = _TrackedTransport(redirect)
    with pytest.raises(AvatcadoError) as failed:
        async with AsyncAvatcado(MOCK_API_KEY, transport=transport) as client:
            await client.vat.validate(PRIVATE)
    assert failed.value.code == "unexpected_redirect"
    assert failed.value.status_code == status
    await client.close()
    assert transport.closes == 1


@pytest.mark.parametrize("kind", ["transport", "api", "decode"])
def test_errors_never_log_echoed_data(caplog, kind):
    def respond(request):
        if kind == "transport":
            raise httpx.ConnectError(ECHO)
        if kind == "api":
            return httpx.Response(
                422,
                json={
                    "error": {"code": "invalid_vat_format", "message": ECHO, "vat_number": PRIVATE}
                },
            )
        return httpx.Response(200, content=ECHO)

    with (
        caplog.at_level(logging.DEBUG),
        Avatcado(MOCK_API_KEY, transport=httpx.MockTransport(respond)) as client,
        pytest.raises(AvatcadoError) as failed,
    ):
        client.vat.validate(PRIVATE, request_id="trace-9")
    err = failed.value
    if kind == "api":
        assert isinstance(err, ValidationError)
        assert err.vat_number == PRIVATE
    assert err.request_id == "trace-9"
    for marker in MARKERS:
        assert marker not in caplog.text + repr(err) + str(err) + err.message
    assert err.__context__ is None


def test_error_carries_rate_headers_and_quota_plan():
    def respond(request):
        return httpx.Response(
            429,
            json={
                "error": {
                    "code": "rate_limit_exceeded",
                    "plan": "pro",
                    "limit": 10000,
                    "resets_at": "2026-03-01T00:00:00Z",
                    "upgrade_url": "https://avatcado.com/dashboard/billing",
                }
            },
            headers={
                "X-Request-Id": "request-5",
                "X-RateLimit-Limit": "10000",
                "X-RateLimit-Remaining": "0",
                "X-Burst-Limit": "60",
                "Retry-After": "1234",
            },
        )

    with Avatcado(MOCK_API_KEY, transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(RateLimitError) as failed:
            client.vat.validate(PRIVATE)
    error = failed.value
    assert error.request_id == "request-5"
    assert error.rate_limit.remaining == 0
    assert error.rate_limit.burst_limit == 60
    assert error.rate_limit.retry_after == error.retry_after == 1234
    assert error.plan == "pro" and error.limit == 10000
    assert error.resets_at == "2026-03-01T00:00:00Z"
    assert error.upgrade_url == "https://avatcado.com/dashboard/billing"


@pytest.mark.parametrize("value", [-1, 0, float("inf"), float("nan")])
def test_bad_budget_fails_before_network(value):
    with pytest.raises(ValueError):
        Avatcado(MOCK_API_KEY, total_timeout=value)


def test_budget_caps_attempt_timeout_and_refuses_retry_after(monkeypatch):
    def respond(request):
        assert 0 < request.extensions["timeout"]["read"] <= 0.1
        return httpx.Response(503, headers={"Retry-After": "5"})

    monkeypatch.setattr("avatcado._base_client._sleep", lambda delay: pytest.fail("slept"))
    with Avatcado(
        MOCK_API_KEY, max_retries=2, transport=httpx.MockTransport(respond), total_timeout=0.1
    ) as client:
        with pytest.raises(AvatcadoError) as failed:
            client.vat.validate(PRIVATE)
    assert failed.value.status_code == 503
    assert failed.value.retry_after == 5


def test_budget_disallows_late_success(monkeypatch):
    now = [0.0]

    def respond(request):
        now[0] += 4
        return httpx.Response(200, json=VALID_RESPONSE)

    monkeypatch.setattr("avatcado._base_client._clock", lambda: now[0])
    with Avatcado(MOCK_API_KEY, transport=httpx.MockTransport(respond), total_timeout=3) as client:
        with pytest.raises(AvatcadoError) as failed:
            client.vat.validate(PRIVATE)
    assert failed.value.code == "timeout"


def test_cancel_sync_prevents_io_and_retry():
    cancelled = Event()
    calls = []

    def respond(request):
        calls.append(request)
        cancelled.set()
        return httpx.Response(503)

    with Avatcado(
        MOCK_API_KEY, transport=httpx.MockTransport(respond), max_retries=3, cancel_event=cancelled
    ) as client:
        for _ in range(2):
            with pytest.raises(AvatcadoError) as failed:
                client.rates.list()
            assert failed.value.code == "cancelled"
    assert len(calls) == 1


async def test_async_budget_interrupts_transport():
    stopped = asyncio.Event()

    async def respond(request):
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    async with AsyncAvatcado(
        MOCK_API_KEY, max_retries=2, transport=httpx.MockTransport(respond), total_timeout=0.02
    ) as client:
        with pytest.raises(AvatcadoError) as failed:
            await asyncio.wait_for(client.rates.list(), timeout=1)
    assert stopped.is_set()
    assert failed.value.code == "timeout"


@pytest.mark.parametrize("during", ["transport", "backoff"])
async def test_async_cancellation_propagates(during, monkeypatch):
    started = asyncio.Event()
    calls = []

    async def sleep(delay):
        started.set()
        await asyncio.Event().wait()

    async def respond(request):
        calls.append(request)
        if during == "transport":
            await sleep(1)
        return httpx.Response(503)

    monkeypatch.setattr("avatcado._base_client._async_sleep", sleep)
    transport = _TrackedTransport(respond)
    async with AsyncAvatcado(
        MOCK_API_KEY, transport=transport, max_retries=2, total_timeout=5
    ) as client:
        task = asyncio.create_task(client.rates.list())
        await asyncio.wait_for(started.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert transport.closes == len(calls) == 1


@pytest.mark.parametrize(
    "untrusted",
    [
        "https://evil.example/redirect",
        "https://docs.avatcado.com/errors/burst_limit_exceeded",
        "https://docs.avatcado.com/errors/rate_limit_exceeded?user=private",
        "https://www.avatcado.com/dashboard/billing#private",
        "https://avatcado.com@other.example/dashboard/billing",
    ],
)
def test_remote_error_urls_must_match_documented_destinations(untrusted):
    body = {
        "error": {"code": "rate_limit_exceeded", "upgrade_url": untrusted, "docs_url": untrusted}
    }
    with Avatcado(
        MOCK_API_KEY, transport=httpx.MockTransport(lambda req: httpx.Response(429, json=body))
    ) as client:
        with pytest.raises(RateLimitError) as failed:
            client.rates.list()
    assert failed.value.docs_url == ""
    assert failed.value.upgrade_url is None


@pytest.mark.parametrize("code", [MOCK_API_KEY, SECRET, PRIVATE, "bad value", "a" * 100])
def test_malformed_error_codes_cannot_expose_secrets(code):
    body = {"error": {"code": code, "docs_url": f"https://docs.avatcado.com/errors/{code}"}}
    with Avatcado(
        MOCK_API_KEY, transport=httpx.MockTransport(lambda req: httpx.Response(400, json=body))
    ) as client:
        with pytest.raises(AvatcadoError) as failed:
            client.rates.list()
    assert failed.value.code == "unknown_error"
    assert failed.value.docs_url == ""


def test_slow_stream_stops_at_budget_and_is_closed(monkeypatch):
    now = [0.0]
    observed = []

    class Slow(httpx.SyncByteStream):
        def __iter__(self):
            for _ in range(10):
                observed.append("read")
                now[0] += 1
                yield b" "

        def close(self):
            observed.append("closed")

    monkeypatch.setattr("avatcado._base_client._clock", lambda: now[0])
    transport = httpx.MockTransport(lambda req: httpx.Response(200, stream=Slow()))
    with Avatcado(MOCK_API_KEY, transport=transport, total_timeout=2) as client:
        with pytest.raises(AvatcadoError) as failed:
            client.rates.list()
    assert failed.value.code == "timeout"
    assert observed == ["read", "read", "closed"]


@pytest.mark.parametrize("value", ["3.5", "+5", "1e2", "1_000", "nan", "-1", "x" * 8000])
def test_malformed_retry_after_ignored(value):
    transport = httpx.MockTransport(
        lambda req: httpx.Response(429, headers={"Retry-After": value})
    )
    with Avatcado(MOCK_API_KEY, transport=transport) as client:
        with pytest.raises(RateLimitError) as failed:
            client.rates.list()
    assert failed.value.retry_after is None
