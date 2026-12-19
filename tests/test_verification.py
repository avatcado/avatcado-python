"""Authenticated callback decoding must use the exact bytes that reached the receiver."""

import hmac
import json

import httpx
import pytest

from avatcado import WebhookVerificationError, verify_webhook

NOW = 1768478400
SECRET = "whsec_fixture"
BODY = (
    '{"event":"test", "data":{"message":"Café", "future":true},'
    '"created_at":"2026-01-15T12:00:00Z"}\n'
).encode()


def sign(body=BODY, timestamp=str(NOW), prefix="X-Avatcado"):
    digest = hmac.new(SECRET.encode(), timestamp.encode() + b"." + body, "sha256").hexdigest()
    return {f"{prefix}-SIGNATURE": "sha256=" + digest, f"{prefix}-Timestamp": timestamp}


@pytest.mark.parametrize("offset", [-300, 0, 300])
@pytest.mark.parametrize("prefix", ["x-avatcado", "X-Avatcado", "X-Vatly"])
def test_accepts_exact_bytes_case_insensitive_headers_and_time_boundary(prefix, offset):
    event = verify_webhook(BODY, sign(prefix=prefix), SECRET, now=NOW + offset)
    assert event.event == "test"
    assert event.data.message == "Café"
    assert event.delivery_id is None
    assert event.raw["data"]["future"] is True


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Avatcado-Signature": "sha256=" + "a" * 64},
        {**sign(), "X-Avatcado-SIGNATURE": "a" * 64},
        {**sign(), "X-Avatcado-SIGNATURE": "sha256=" + "a" * 64},
        {**sign(), "X-Avatcado-SIGNATURE": "sha256=" + "é" * 64},
        {**sign(), "x-avatcado-signature": sign()["X-Avatcado-SIGNATURE"]},
        {**sign(), "x-vatly-signature": "sha256=" + "b" * 64},
        {**sign(), "x-vatly-timestamp": "2000"},
        {**sign(), "x-avatcado-event": "validation.failed"},
        httpx.Headers(list(sign().items()) * 2),
        sign(timestamp=" " + str(NOW)),
        sign(timestamp="0" + str(NOW)),
        sign(timestamp=str(NOW) + ".0"),
        sign(timestamp="1" * 5000),
        sign(timestamp=str(NOW + 301)),
        sign(timestamp=str(NOW - 301)),
    ],
)
def test_missing_malformed_conflicting_or_expired_headers_are_rejected(headers):
    with pytest.raises(WebhookVerificationError) as failed:
        verify_webhook(BODY, headers, SECRET, now=NOW)
    text = str(failed.value) + repr(failed.value)
    for marker in ["Café", SECRET, "sha256", sign()["X-Avatcado-SIGNATURE"]]:
        assert marker not in text


@pytest.mark.parametrize(
    "body", [BODY.rstrip(), json.dumps(json.loads(BODY)).encode(), BODY + b" "]
)
def test_tampering_even_whitespace_is_rejected(body):
    with pytest.raises(WebhookVerificationError):
        verify_webhook(body, sign(), SECRET, now=NOW)


@pytest.mark.parametrize("body", [b"{}", b"[]", b"no", b"\xff", b'{"a":1,"a":2}'])
def test_invalid_signed_payload(body):
    with pytest.raises(WebhookVerificationError) as failed:
        verify_webhook(body, sign(body), SECRET, now=NOW)
    assert failed.value.code == "invalid_webhook_payload"
    assert failed.value.__context__ is None


def test_unknown_event_is_preserved_without_trusting_unsigned_header():
    body = b'{"event":"future","data":{"result":3},"created_at":"2026-01-15T12:00:00Z"}'
    event = verify_webhook(body, sign(body), SECRET, now=NOW)
    assert event.event == "future" and event.data == {"result": 3}


@pytest.mark.parametrize("now", [float("inf"), float("nan")])
def test_nonfinite_clocks_cannot_bypass_replay_checks(now):
    with pytest.raises(ValueError):
        verify_webhook(BODY, sign(), SECRET, now=now)


@pytest.mark.parametrize("tolerance", [0, 300])
def test_tolerance_is_inclusive(tolerance):
    verify_webhook(BODY, sign(), SECRET, now=NOW + tolerance, tolerance=tolerance)


@pytest.mark.parametrize("tolerance", [float("inf"), float("nan"), -1, 301, True])
def test_invalid_tolerance_cannot_disable_replay_checks(tolerance):
    with pytest.raises(ValueError):
        verify_webhook(BODY, sign(), SECRET, now=NOW, tolerance=tolerance)


def test_wrong_or_empty_secrets_and_parsed_bodies_rejected():
    with pytest.raises(WebhookVerificationError):
        verify_webhook(BODY, sign(), "wrong", now=NOW)
    with pytest.raises(ValueError):
        verify_webhook(BODY, sign(), "", now=NOW)
    with pytest.raises(TypeError):
        verify_webhook(BODY.decode(), sign(), SECRET, now=NOW)


def test_legacy_and_canonical_accepted_together():
    headers = {
        **sign(),
        **sign(prefix="x-vatly"),
        "X-Avatcado-Delivery-Id": "fixture",
        "X-Avatcado-Event": "test",
    }
    assert verify_webhook(BODY, headers, SECRET, now=NOW).delivery_id == "fixture"
