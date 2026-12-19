"""Regression cases for malformed success responses and forward compatibility."""

from copy import deepcopy
from typing import get_type_hints

import httpx
import pytest

from avatcado import AsyncAvatcado, Avatcado, AvatcadoError, ResponseError, is_batch_success
from tests.conftest import (
    ASYNC_BATCH_RESPONSE,
    ASYNC_SINGLE_RESPONSE,
    BATCH_RESPONSE,
    GET_RATE_RESPONSE,
    MOCK_API_KEY,
    VALID_RESPONSE,
)


def test_runtime_type_hints_are_resolvable():
    assert "return" in get_type_hints(is_batch_success)


def test_preserves_unknown_fields_outside_repr():
    payload = deepcopy(VALID_RESPONSE)
    payload["version"] = 2
    payload["data"]["future"] = {"mutable": "sensitive"}
    payload["meta"]["new_field"] = [True]
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json=payload))
    with Avatcado(MOCK_API_KEY, transport=transport) as client:
        response = client.vat.validate("NL123456789B01")
    assert response.raw == payload
    assert "sensitive" not in repr(response)


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (("data", "valid"), "false"),
        (("data", "valid"), 1),
        (("data", "valid"), None),
        (("data", "company", "address"), 12),
        (("data", "company", "name"), True),
        (("data", "country_code"), []),
        (("data", "consultation_number"), 123),
        (("meta", "stale"), 0),
        (("meta", "source_status"), {}),
        (("meta", "request_duration_ms"), True),
        (("meta", "request_id"), None),
        (("meta", "request_id"), ""),
    ],
)
def test_wrong_types_must_never_turn_into_valid_answers(path, value):
    body = deepcopy(VALID_RESPONSE)
    target = body
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json=body))
    with Avatcado(MOCK_API_KEY, transport=transport) as client:
        with pytest.raises(AvatcadoError) as failed:
            client.vat.validate("NL123456789B01", request_id="x")
    assert failed.value.code == "parse_error"
    assert failed.value.request_id == "x"
    assert failed.value.status_code == 200


@pytest.mark.parametrize(
    ("template", "key", "value", "operation"),
    [
        (GET_RATE_RESPONSE, "standard_rate", True, lambda c: c.rates.get("NL")),
        (GET_RATE_RESPONSE, "other_rates", {}, lambda c: c.rates.get("NL")),
        (BATCH_RESPONSE, "results", {}, lambda c: c.vat.validate_batch(["DE111111111"])),
        (BATCH_RESPONSE, "results", [], lambda c: c.vat.validate_batch(["DE111111111"])),
        (
            ASYNC_SINGLE_RESPONSE,
            "status",
            "completed",
            lambda c: c.async_vat.validate("DE111111111"),
        ),
        (
            ASYNC_BATCH_RESPONSE,
            "status",
            "completed",
            lambda c: c.async_vat.validate_batch(["DE111111111"]),
        ),
        (
            ASYNC_BATCH_RESPONSE,
            "batch_id",
            " ",
            lambda c: c.async_vat.validate_batch(["DE111111111"]),
        ),
        (
            ASYNC_BATCH_RESPONSE,
            "accepted",
            0,
            lambda c: c.async_vat.validate_batch(["DE111111111"]),
        ),
        (
            ASYNC_BATCH_RESPONSE,
            "batch_id",
            None,
            lambda c: c.async_vat.validate_batch(["DE111111111"]),
        ),
    ],
)
def test_invalid_shapes(template, key, value, operation):
    payload = deepcopy(template)
    payload["data"][key] = value
    status = 202 if template in (ASYNC_BATCH_RESPONSE, ASYNC_SINGLE_RESPONSE) else 200
    transport = httpx.MockTransport(lambda req: httpx.Response(status, json=payload))
    with Avatcado(MOCK_API_KEY, transport=transport) as client:
        with pytest.raises(AvatcadoError) as failed:
            operation(client)
    assert failed.value.code == "parse_error"


@pytest.mark.parametrize(
    ("status", "body", "operation"),
    [
        (206, VALID_RESPONSE, lambda c: c.vat.validate("DE111111111")),
        (200, ASYNC_SINGLE_RESPONSE, lambda c: c.async_vat.validate("DE111111111")),
        (200, ASYNC_BATCH_RESPONSE, lambda c: c.async_vat.validate_batch(["DE111111111"])),
    ],
)
async def test_unexpected_success_status_retains_context(status, body, operation):
    transport = httpx.MockTransport(
        lambda req: httpx.Response(status, json=body, headers={"x-request-id": "from-header"})
    )
    with Avatcado(MOCK_API_KEY, transport=transport) as client:
        with pytest.raises(ResponseError) as sync_error:
            operation(client)
    async with AsyncAvatcado(MOCK_API_KEY, transport=transport) as async_client:
        with pytest.raises(ResponseError) as async_error:
            await operation(async_client)
    for failed in [sync_error, async_error]:
        assert failed.value.code == "parse_error"
        assert failed.value.status_code == status
        assert failed.value.request_id == "from-header"


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "pending", "batch_id": None},
        {"batch_id": ""},
        {},
        {"total": 0, "rejected": [], "batch_id": None},
    ],
)
def test_fully_rejected_batch_must_be_completed_without_an_id(changes):
    item = {"vat_number": "XX", "error": {"code": "invalid_vat_format", "message": "Invalid"}}
    data = {"status": "completed", "total": 1, "accepted": 0, "rejected": [item]}
    body = {"data": {**data, **changes}, "meta": {"request_id": "id"}}
    transport = httpx.MockTransport(lambda req: httpx.Response(202, json=body))
    with Avatcado(MOCK_API_KEY, transport=transport) as client:
        with pytest.raises(ResponseError) as failed:
            client.async_vat.validate_batch(["XX"])
    assert failed.value.code == "parse_error"


def test_rejects_duplicate_fields():
    body = (
        b'{"data":{"valid":false,"valid":true,"vat_number":"DE111111111",'
        b'"country_code":"DE","requested_at":"today"},"meta":{"request_id":"r"}}'
    )
    with Avatcado(
        MOCK_API_KEY, transport=httpx.MockTransport(lambda req: httpx.Response(200, content=body))
    ) as client:
        with pytest.raises(AvatcadoError) as failed:
            client.vat.validate("DE111111111")
    assert failed.value.code == "parse_error"


def test_legacy_batch_metadata_stays_tolerant():
    from avatcado import BatchItemMeta, BatchResultSuccess

    result = BatchResultSuccess.from_dict({"data": VALID_RESPONSE["data"], "meta": "legacy"})
    assert result.meta == BatchItemMeta()
