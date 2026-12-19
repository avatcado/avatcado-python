"""Use an asynchronous client for EORI and VAT rates with two local HTTP fixtures."""

from __future__ import annotations

import asyncio
from typing import Tuple

from avatcado.testing import FakeTransport


async def run() -> Tuple[bool, float]:
    fake = FakeTransport()
    fake.respond(
        "GET",
        "/v1/eori/validate",
        query={"eori_number": "NL111111111", "cache": "false"},
        json={
            "data": {
                "valid": True,
                "eori_number": "NL111111111",
                "country_code": "NL",
                "company": None,
                "requested_at": "2026-01-15T12:00:00Z",
            },
            "meta": {"mode": "test", "source": "test", "source_status": "live"},
        },
    )
    fake.respond(
        "GET",
        "/v1/rates/NL",
        json={
            "data": {
                "country_code": "NL",
                "country_name": "Netherlands",
                "currency": "EUR",
                "standard_rate": 21,
                "other_rates": [],
                "updated_at": "2026-01-01T00:00:00Z",
            },
            "meta": {},
        },
    )

    async with fake.async_client() as client:
        trader = await client.eori.validate("NL111111111", cache=False)
        rates = await client.rates.get(trader.data.country_code)
    fake.assert_done()
    return trader.data.valid, rates.data.standard_rate


if __name__ == "__main__":
    print(asyncio.run(run()))
