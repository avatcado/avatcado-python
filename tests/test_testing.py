"""Applications can exercise real SDK parsing without global mocks or credentials."""

import asyncio

import pytest

from avatcado import UpstreamError, verify_webhook
from avatcado.testing import FakeTransport, signed_webhook_headers
from tests.conftest import BATCH_RESPONSE, VALID_RESPONSE


def test_offline_client_matches_requests_and_replies_in_order(monkeypatch):
    monkeypatch.setenv("AVATCADO_API_KEY", "avat_live_unrelated")
    fake = FakeTransport().vat("DE111111111", valid=True).vat("DE000000000", valid=False)
    fake.error(503, "upstream_unavailable", headers={"Retry-After": "9"})
    with fake.client() as client:
        assert client._config.api_key != "avat_live_unrelated"
        assert client.vat.validate("DE111111111", request_id="x").meta.request_id == "x"
        assert not client.vat.validate("DE000000000").data.valid
        with pytest.raises(UpstreamError) as failed:
            client.vat.validate("DE999999999")
    assert failed.value.retry_after == 9
    assert fake.call_count == 3
    fake.assert_done()


def test_unexpected_and_missing_calls_fail_without_logging_customer_info():
    fake = FakeTransport().vat("DE111111111", valid=True)
    with fake.client() as client:
        with pytest.raises(AssertionError) as mismatch:
            client.vat.validate("DE000000000")
        assert "DE000000000" not in repr(mismatch.value)
        assert "DE111111111" not in repr(mismatch.value)
        with pytest.raises(AssertionError):
            fake.assert_done()
        client.vat.validate("DE111111111")
        with pytest.raises(AssertionError):
            client.vat.validate("DE111111111")


async def test_custom_http_fixture_matches_exact_body():
    fake = FakeTransport().respond(
        "POST",
        "/v1/validate/batch",
        json=BATCH_RESPONSE,
        body={"vat_numbers": ["NL123456789B01", "DE987654321"], "cache": False},
    )
    async with fake.async_client() as client:
        with pytest.raises(AssertionError):
            await client.vat.validate_batch(["DE987654321"])
        result = await client.vat.validate_batch(["NL123456789B01", "DE987654321"], cache=False)
        assert result.summary.succeeded == 2
    fake.assert_done()


def test_custom_response_is_snapshotted():
    body = {**VALID_RESPONSE}
    fake = FakeTransport().respond("GET", "/v1/validate", json=body)
    body.clear()
    with fake.client() as client:
        assert client.vat.validate("NL123456789B01").data.valid


async def test_parallel_clients_are_isolated():
    async def exercise(valid):
        fake = FakeTransport().vat("DE111111111", valid=valid)
        async with fake.async_client() as client:
            response = await client.vat.validate("DE111111111")
        fake.assert_done()
        return response.data.valid

    assert await asyncio.gather(exercise(True), exercise(False)) == [True, False]


def test_test_headers_use_wire_format():
    body = b'{"event":"test","data":{"message":"ok"},"created_at":"2026-01-15T12:00:00Z"}'
    secret = "local-test"
    headers = signed_webhook_headers(body, secret, timestamp=1768478400)
    assert verify_webhook(body, headers, secret, now=1768478400).event == "test"
