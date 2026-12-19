from __future__ import annotations

from typing import Any, Dict

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--gateway", action="store_true", help="Run the isolated gateway tests")


MOCK_API_KEY = "avat_live_test123"
BASE_URL = "https://api.avatcado.com"

VALID_RESPONSE: Dict[str, Any] = {
    "data": {
        "valid": True,
        "vat_number": "NL123456789B01",
        "country_code": "NL",
        "company": {"name": "Test BV", "address": "Amsterdam, Netherlands"},
        "requested_at": "2026-03-18T12:00:00Z",
    },
    "meta": {
        "request_id": "req_abc123",
        "request_duration_ms": 150,
        "source": "vies",
        "source_status": "live",
        "cached": False,
        "stale": False,
    },
}

# National registry fallback: VIES was down for RO, ANAF answered. Fallback responses never
# carry a consultation_number and are never served from cache.
FALLBACK_RESPONSE: Dict[str, Any] = {
    "data": {
        "valid": True,
        "vat_number": "RO555555555",
        "country_code": "RO",
        "company": {"name": "Test SRL", "address": "Bucharest, Romania"},
        "requested_at": "2026-03-18T12:00:00Z",
    },
    "meta": {
        "request_id": "req_fallback",
        "request_duration_ms": 420,
        "source": "anaf",
        "source_status": "fallback",
        "cached": False,
        "stale": False,
    },
}

RATE_LIMIT_HEADERS = {
    "x-ratelimit-limit": "100",
    "x-ratelimit-remaining": "99",
    "x-ratelimit-reset": "2026-04-01T00:00:00Z",
}

BATCH_RESPONSE: Dict[str, Any] = {
    "data": {
        "results": [
            {
                "data": {
                    "valid": True,
                    "vat_number": "NL123456789B01",
                    "country_code": "NL",
                    "company": {"name": "Test BV", "address": "Amsterdam"},
                    "requested_at": "2026-03-18T12:00:00Z",
                },
                "meta": {
                    "source": "vies",
                    "source_status": "live",
                    "cached": False,
                    "stale": False,
                },
            },
            {
                "data": {
                    "valid": True,
                    "vat_number": "DE987654321",
                    "country_code": "DE",
                    "company": {"name": "Test GmbH", "address": "Berlin"},
                    "requested_at": "2026-03-18T12:00:01Z",
                },
                "meta": {
                    "source": "vies",
                    "source_status": "live",
                    "cached": False,
                    "stale": False,
                },
            },
        ],
        "summary": {"total": 2, "succeeded": 2, "failed": 0},
    },
    "meta": {
        "request_id": "req_batch1",
        "request_duration_ms": 300,
    },
}

LIST_RATES_RESPONSE: Dict[str, Any] = {
    "data": [
        {
            "country_code": "NL",
            "country_name": "Netherlands",
            "currency": "EUR",
            "standard_rate": 21,
            "other_rates": [{"rate": 9, "type": "reduced"}, {"rate": 0, "type": "zero"}],
            "updated_at": "2026-01-01T00:00:00Z",
        },
        {
            "country_code": "DE",
            "country_name": "Germany",
            "currency": "EUR",
            "standard_rate": 19,
            "other_rates": [{"rate": 7, "type": "reduced"}],
            "updated_at": "2026-01-01T00:00:00Z",
        },
    ],
    "meta": {"request_id": "req_rates1", "count": 2},
}

GET_RATE_RESPONSE: Dict[str, Any] = {
    "data": {
        "country_code": "NL",
        "country_name": "Netherlands",
        "currency": "EUR",
        "standard_rate": 21,
        "other_rates": [{"rate": 9, "type": "reduced"}, {"rate": 0, "type": "zero"}],
        "updated_at": "2026-01-01T00:00:00Z",
    },
    "meta": {"request_id": "req_rate_nl"},
}

ASYNC_SINGLE_RESPONSE: Dict[str, Any] = {
    "data": {
        "request_id": "550e8400-e29b-41d4-a716-446655440000",
        "status": "pending",
        "vat_number": "DE123456789",
    },
    "meta": {
        "request_id": "req_async1",
    },
}

ASYNC_BATCH_RESPONSE: Dict[str, Any] = {
    "data": {
        "batch_id": "660e8400-e29b-41d4-a716-446655440000",
        "status": "pending",
        "total": 2,
        "accepted": 2,
        "rejected": [],
    },
    "meta": {
        "request_id": "req_async_batch1",
    },
}
