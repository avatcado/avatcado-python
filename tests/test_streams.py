"""Responses that fail after the HTTP headers have already arrived."""

from __future__ import annotations

import asyncio
from threading import Event

import httpx
import pytest

from avatcado import (
    AsyncAvatcado,
    AuthenticationError,
    Avatcado,
    AvatcadoError,
    RateLimitError,
    RequestCancelledError,
    RequestTimeoutError,
)
from tests.conftest import MOCK_API_KEY

# A complete-looking JSON prefix still cannot prove the server refused a write.
PREFIX = (
    b'{"error":{"code":"burst_limit_exceeded","message":"slow down"},'
    b'"meta":{"request_id":"untrusted"}}'
)


class BrokenBody(httpx.SyncByteStream, httpx.AsyncByteStream):
    def __init__(self, *, fail_close=False):
        self.closes = 0
        self.fail_close = fail_close

    def __iter__(self):
        yield PREFIX
        raise httpx.ReadTimeout("private stream detail")

    async def __aiter__(self):
        yield PREFIX
        raise httpx.ReadTimeout("private stream detail")

    def close(self):
        self.closes += 1
        if self.fail_close:
            raise OSError("private close detail")

    async def aclose(self):
        self.close()


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize(
    ("status", "wait", "error", "delays"),
    [
        (200, 30, RequestTimeoutError, []),
        (401, 2, AuthenticationError, []),
        (429, 2, RateLimitError, []),
        (502, 2, AvatcadoError, [2]),
        (503, 2, AvatcadoError, [2]),
        (504, 2, AvatcadoError, [2]),
        (503, 30, AvatcadoError, []),
    ],
)
async def test_error_headers_survive_read_timeout(
    asynchronous, status, wait, error, delays, monkeypatch
):
    sleeps = []
    streams = []

    async def sleep(delay):
        sleeps.append(delay)

    def serve(request):
        streams.append(BrokenBody())
        return httpx.Response(
            status,
            headers={"Retry-After": str(wait), "X-Request-Id": "trace", "X-Burst-Remaining": "0"},
            stream=streams[-1],
        )

    monkeypatch.setattr("avatcado._base_client._sleep", sleeps.append)
    monkeypatch.setattr("avatcado._base_client._async_sleep", sleep)
    options = dict(max_retries=1, max_retry_delay=5, transport=httpx.MockTransport(serve))
    with pytest.raises(error) as caught:
        if asynchronous:
            async with AsyncAvatcado(MOCK_API_KEY, **options) as client:
                await client.rates.list()
        else:
            with Avatcado(MOCK_API_KEY, **options) as client:
                client.rates.list()
    assert sleeps == delays
    assert [s.closes for s in streams] == [1] * (1 + len(delays))
    failure = caught.value
    assert failure.status_code == status and failure.request_id == "trace"
    assert failure.rate_limit.burst_remaining == 0 and failure.retry_after == wait
    assert failure.code == ("timeout" if status == 200 else "unknown_error")
    assert failure.__context__ is None and "private" not in repr(failure)


@pytest.mark.parametrize("asynchronous", [False, True])
async def test_interrupted_burst_response_never_replays_a_write(asynchronous):
    streams = []

    def serve(request):
        assert request.method == "POST"
        streams.append(BrokenBody())
        return httpx.Response(429, stream=streams[-1])

    options = dict(max_retries=1, max_retry_delay=0, transport=httpx.MockTransport(serve))
    with pytest.raises(RateLimitError) as caught:
        if asynchronous:
            async with AsyncAvatcado(MOCK_API_KEY, **options) as client:
                await client.vat.validate_batch(["DE111111111"])
        else:
            with Avatcado(MOCK_API_KEY, **options) as client:
                client.vat.validate_batch(["DE111111111"])
    assert caught.value.code == "unknown_error"
    assert [s.closes for s in streams] == [1]


@pytest.mark.parametrize("asynchronous", [False, True])
async def test_failed_stream_cleanup_preserves_primary_timeout(asynchronous):
    body = BrokenBody(fail_close=True)
    transport = httpx.MockTransport(lambda req: httpx.Response(200, stream=body))
    with pytest.raises(RequestTimeoutError) as caught:
        if asynchronous:
            async with AsyncAvatcado(MOCK_API_KEY, transport=transport) as client:
                await client.rates.list()
        else:
            with Avatcado(MOCK_API_KEY, transport=transport) as client:
                client.rates.list()
    assert body.closes == 1 and caught.value.__context__ is None


async def test_task_cancellation_survives_failed_response_close():
    started = asyncio.Event()

    class Waiting(BrokenBody):
        async def __aiter__(self):
            started.set()
            await asyncio.Event().wait()
            yield b""

    body = Waiting(fail_close=True)
    transport = httpx.MockTransport(lambda req: httpx.Response(200, stream=body))
    async with AsyncAvatcado(MOCK_API_KEY, transport=transport) as client:
        task = asyncio.create_task(client.rates.list())
        await asyncio.wait_for(started.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert body.closes == 1


def test_sync_cancel_survives_failed_response_close():
    cancelled = Event()

    class Stopped(BrokenBody):
        def __iter__(self):
            cancelled.set()
            yield b""

    body = Stopped(fail_close=True)
    transport = httpx.MockTransport(lambda req: httpx.Response(200, stream=body))
    with Avatcado(MOCK_API_KEY, cancel_event=cancelled, transport=transport) as client:
        with pytest.raises(RequestCancelledError):
            client.rates.list()
    assert body.closes == 1


@pytest.mark.parametrize("asynchronous", [False, True])
async def test_context_exit_preserves_the_primary_exception(asynchronous):
    class Transport(httpx.MockTransport):
        def close(self):
            raise OSError("cleanup")

        async def aclose(self):
            self.close()

    for failure in (False, True):
        transport = Transport(lambda request: pytest.fail("unexpected request"))
        with pytest.raises(ValueError if failure else OSError):
            if asynchronous:
                async with AsyncAvatcado(MOCK_API_KEY, transport=transport):
                    if failure:
                        raise ValueError("primary")
            else:
                with Avatcado(MOCK_API_KEY, transport=transport):
                    if failure:
                        raise ValueError("primary")
