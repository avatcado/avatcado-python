"""A clean typed consumer for both the wheel and the source distribution."""

from __future__ import annotations

import asyncio
import sys
from importlib.metadata import version
from pathlib import Path

import avatcado
from avatcado import (
    AsyncAvatcado,
    Avatcado,
    BatchResultSuccess,
    RateLimitError,
    ValidationCompleted,
    WebhookConfig,
    WebhookResponse,
    verify_webhook,
)
from avatcado.testing import FakeTransport, signed_webhook_headers


def validate(client: Avatcado) -> bool:
    result: avatcado.ValidateResponse = client.vat.validate("DE111111111")
    return result.data.valid


async def validate_async(client: AsyncAvatcado) -> bool:
    result: avatcado.ValidateResponse = await client.vat.validate("DE000000000")
    return result.data.valid


async def main() -> None:
    origin = Path(avatcado.__file__).resolve()
    assert Path(sys.prefix).resolve() in origin.parents
    assert (origin.parent / "py.typed").is_file()
    assert version("avatcado") == avatcado.__version__ == sys.argv[1]

    fake = FakeTransport().vat("DE111111111", valid=True)
    fake.error(429, "burst_limit_exceeded", headers={"Retry-After": "7"})
    with fake.client() as client:
        assert validate(client)
        try:
            client.vat.validate("DE666666666")
        except RateLimitError as error:
            assert error.retry_after == 7
        else:
            raise AssertionError("Expected a typed rate limit error")
    fake.assert_done()

    other = FakeTransport().vat("DE000000000", valid=False)
    async with other.async_client() as async_client:
        assert not await validate_async(async_client)
    other.assert_done()

    raw = (
        b'{"event":"validation.completed","created_at":"2026-01-15T12:00:00Z",'
        b'"data":{"vat_number":"DE111111111","valid":true,"country_code":"DE",'
        b'"company":null,"requested_at":"2026-01-15T12:00:00Z"},'
        b'"meta":{"request_id":"offline-job","source":"vies","source_status":"live"}}'
    )
    headers = signed_webhook_headers(raw, "offline")
    event = verify_webhook(raw, headers, "offline")
    assert isinstance(event, ValidationCompleted)
    assert event.data.valid and event.meta.request_id == "offline-job"


def typecheck(client: Avatcado) -> None:
    """Static checks for legacy methods, new types and optional fields. Never invoked."""
    eori: avatcado.EoriValidateResponse = client.eori.validate("NL111111111")
    if eori.data.company:
        print(eori.data.company.name is not None)
    config: WebhookResponse[WebhookConfig] = client.webhooks.get_config()
    assert config.data.enabled
    for item in client.vat.validate_batch(["DE111111111"]).results:
        if isinstance(item, BatchResultSuccess):
            assert isinstance(item.data.valid, bool)
        else:
            assert isinstance(item.error.code, str)


if __name__ == "__main__":
    asyncio.run(main())
