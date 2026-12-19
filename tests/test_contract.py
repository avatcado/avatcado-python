"""Exercise the same public API examples through both Python clients, entirely offline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest

import avatcado

CONTRACT = json.loads((Path(__file__).parent / "fixtures/contract-v1.json").read_text("utf-8"))
CASES = CONTRACT["cases"]
CALLBACKS = [(c["id"], hook) for c in CASES for hook in c.get("callbacks", [])]
ORIGIN = "https://client.example.test"
KEY = "avat_test_sdk_fixture"


def invoke(client: Any, case: dict[str, Any]) -> Any:
    """Map fixture inputs to public methods, including explicit False and omitted flags."""
    request = case["request"]
    url = urlsplit(request["path"])
    params: dict[str, Any] = dict(parse_qsl(url.query))
    for flag in ("cache", "fallback"):
        if flag in params:
            params[flag] = params[flag] == "true"
    if "limit" in params:
        params["limit"] = int(params["limit"])
    params.update(request.get("body", {}))
    params["request_id"] = request["headers"]["x-request-id"]
    operation = case["operation"]
    if operation == "getVatRateByCountry":
        return client.rates.get(url.path.split("/")[3], **params)
    if operation in ("getWebhookDelivery", "replayWebhookDelivery"):
        params["delivery_id"] = url.path.split("/")[4]

    methods = {
        "validateVatNumber": client.vat.validate,
        "batchValidateVatNumbers": client.vat.validate_batch,
        "asyncValidateVatNumber": client.async_vat.validate,
        "asyncBatchValidateVatNumbers": client.async_vat.validate_batch,
        "validateEoriNumber": client.eori.validate,
        "listVatRates": client.rates.list,
        "getWebhookConfig": client.webhooks.get_config,
        "putWebhookConfig": client.webhooks.set_config,
        "deleteWebhookConfig": client.webhooks.delete_config,
        "testWebhook": client.webhooks.test,
        "listWebhookDeliveries": client.webhooks.list_deliveries,
        "getWebhookDelivery": client.webhooks.get_delivery,
        "replayWebhookDelivery": client.webhooks.replay_delivery,
    }
    return methods[operation](**params)


def check_fields(actual: Any, wire: Any) -> None:
    """Check all modeled fields while allowing optional attributes to default to None."""
    if isinstance(wire, list):
        assert len(wire) == len(actual)
        for value, item in zip(actual, wire):
            check_fields(value, item)
    elif isinstance(wire, dict):
        if isinstance(actual, avatcado.AsyncBatchRejectedItem):
            assert actual.vat_number == wire["vat_number"]
            assert actual.error_code == wire["error"]["code"]
            assert actual.error_message == wire["error"]["message"]
            return
        if isinstance(actual, avatcado.VatValidationResult):
            assert actual.consultation_number == wire.get("consultation_number")
        for key, value in wire.items():
            field = actual[key] if isinstance(actual, dict) else getattr(actual, key)
            check_fields(field, value)
    elif isinstance(wire, bool):
        assert actual is wire
    else:
        assert actual == wire


def test_operation_and_event_coverage() -> None:
    assert CONTRACT["version"] == 1
    assert len({c["operation"] for c in CASES}) == 14
    assert len({json.loads(hook["body"])["event"] for _, hook in CALLBACKS}) == 4


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
async def test_contract(case: dict[str, Any], asynchronous: bool) -> None:
    sent: list[httpx.Request] = []
    response = case["response"]
    headers, body = response["headers"], response["body"]

    def respond(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(response["status"], headers=headers, json=body)

    transport = httpx.MockTransport(respond)
    result: Any
    try:
        if asynchronous:
            async with avatcado.AsyncAvatcado(KEY, base_url=ORIGIN, transport=transport) as client:
                result = await invoke(client, case)
        else:
            with avatcado.Avatcado(KEY, base_url=ORIGIN, transport=transport) as sync_client:
                result = invoke(sync_client, case)
    except avatcado.AvatcadoError as error:
        if "error" not in body:
            raise
        assert error.status_code == response["status"]
        assert error.request_id == body["meta"]["request_id"]
        # The SDK sanitizes messages before constructing exceptions.
        check_fields(error, {k: v for k, v in body["error"].items() if k != "message"})
        limits = error.rate_limit
    else:
        assert "error" not in body
        assert result.raw == body
        check_fields(result.meta, body["meta"])
        data = result if isinstance(result, avatcado.BatchValidateResponse) else result.data
        check_fields(data, body["data"])
        limits = result.rate_limit

    expected = case["request"]
    (request,) = sent
    target = httpx.URL(ORIGIN + expected["path"])
    assert request.method == expected["method"]
    assert request.url.copy_with(query=None) == target.copy_with(query=None)
    assert sorted(request.url.params.multi_items()) == sorted(target.params.multi_items())
    assert request.headers["authorization"] == "Bearer " + KEY
    for name, value in expected["headers"].items():
        assert request.headers[name] == value
    assert (json.loads(request.content) if request.content else None) == expected.get("body")

    def number(key: str) -> int | None:
        return int(headers[key]) if key in headers else None

    assert limits == avatcado.RateLimitInfo(
        limit=number("x-ratelimit-limit"),
        remaining=number("x-ratelimit-remaining"),
        reset=headers.get("x-ratelimit-reset"),
        retry_after=number("retry-after"),
        burst_limit=number("x-burst-limit"),
        burst_remaining=number("x-burst-remaining"),
    )


@pytest.mark.parametrize("hook", [h for _, h in CALLBACKS], ids=[name for name, _ in CALLBACKS])
def test_callback(hook: dict[str, Any]) -> None:
    body = hook["body"].encode("utf-8")
    headers = hook["headers"]
    now = int(headers["x-avatcado-timestamp"])
    secret = CONTRACT["webhook_secret"]
    event = avatcado.verify_webhook(body, headers, secret, now=now)
    assert event.raw == json.loads(body)
    check_fields(event, json.loads(body))
    with pytest.raises(avatcado.WebhookVerificationError):
        avatcado.verify_webhook(body + b" ", headers, secret, now=now)
    with pytest.raises(avatcado.WebhookVerificationError):
        avatcado.verify_webhook(body, headers, secret, now=now + 301)
