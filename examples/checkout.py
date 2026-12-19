"""A checkout decision CLI. Use --scenario to exercise a synthetic failure or fallback."""

from __future__ import annotations

import argparse
from typing import Literal

import httpx

from avatcado import Avatcado, AvatcadoError, ValidationError
from avatcado.testing import FakeTransport

Decision = Literal["registered", "not_registered", "correct_format", "pending", "review"]


def check(client: Avatcado, number: str) -> Decision:
    """Preserve pending orders when an API check cannot finish."""
    try:
        result = client.vat.validate(number)
    except ValidationError as error:
        return "correct_format" if error.code == "invalid_vat_format" else "pending"
    except AvatcadoError:
        # Keep the order open and let the server investigate or schedule a later check.
        return "pending"

    if result.meta.stale or result.meta.source_status not in ("live", "cached"):
        # A domestic registration alone may be insufficient for this store's workflow.
        return "review"
    return "registered" if result.data.valid else "not_registered"


SCENARIOS = {
    "valid": "DE111111111",
    "invalid": "DE000000000",
    "malformed": "DE123",
    "outage": "DE999999999",
    "quota": "DE777777777",
    "network": "DE111111111",
    "stale": "DE555555555",
    "fallback": "RO555555555",
}


def _offline(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("Offline", request=request)


def demo(scenario: str) -> Decision:
    number = SCENARIOS[scenario]
    fake = FakeTransport()
    if scenario == "network":
        with Avatcado("avat_test_offline", transport=httpx.MockTransport(_offline)) as client:
            return check(client, number)
    if scenario == "outage":
        fake.error(503, "upstream_unavailable")
    elif scenario == "quota":
        fake.error(429, "rate_limit_exceeded")
    elif scenario == "malformed":
        fake.error(422, "invalid_vat_format")
    elif scenario == "stale":
        fake.vat(number, valid=True, source_status="unavailable", stale=True)
    elif scenario == "fallback":
        fake.vat(number, valid=True, source_status="fallback", source="anaf")
    else:
        fake.vat(number, valid=scenario == "valid")
    with fake.client() as client:
        decision = check(client, number)
    fake.assert_done()
    return decision


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=SCENARIOS, default="valid")
    print(demo(parser.parse_args().scenario))
