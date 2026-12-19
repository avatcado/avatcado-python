"""Run application code without credentials, network access or persistent data."""

import json
import sqlite3
from contextlib import closing

import httpx
import pytest

from avatcado import WebhookVerificationError
from avatcado.testing import FakeTransport, signed_webhook_headers
from examples import async_checks, checkout, first_request, webhook_receiver
from tests.conftest import VALID_RESPONSE


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("valid", "registered"),
        ("invalid", "not_registered"),
        ("malformed", "correct_format"),
        ("outage", "pending"),
        ("quota", "pending"),
        ("network", "pending"),
        ("stale", "review"),
        ("fallback", "review"),
    ],
)
def test_checkout(scenario, expected):
    assert checkout.demo(scenario) == expected


def test_checkout_does_not_tell_the_customer_to_fix_our_bad_parameters():
    fake = FakeTransport().error(422, "validation_error")
    with fake.client() as client:
        assert checkout.check(client, "DE111111111") == "pending"


def test_first_request_requires_test_key(monkeypatch):
    for key in ["", "avat_live_never"]:
        monkeypatch.setenv("AVATCADO_API_KEY", key)
        with pytest.raises(SystemExit):
            first_request.run(test_mode=True)


def test_first_request_can_run_with_test_key_and_custom_transport(monkeypatch):
    monkeypatch.setenv("AVATCADO_API_KEY", "avat_test_offline")
    fake = FakeTransport().vat("DE111111111", valid=True)
    assert first_request.run(test_mode=True, transport=fake) is True
    fake.assert_done()


async def test_async_example():
    assert await async_checks.run() == (True, 21)


def test_signed_webhook_is_applied_once_across_replay_and_restarts(tmp_path):
    secret = "local-secret"
    file = tmp_path / "events.db"
    payload = {
        "event": "validation.completed",
        "created_at": "2026-01-15T12:00:00Z",
        "data": VALID_RESPONSE["data"],
        "meta": {"request_id": "job-1", "source_status": "live"},
    }
    for delivery in ("original", "replay"):
        body = json.dumps(payload, sort_keys=delivery == "replay").encode()
        headers = signed_webhook_headers(body, secret)
        headers["X-Avatcado-Delivery-Id"] = delivery
        with closing(sqlite3.connect(file)) as db:
            assert webhook_receiver.receive(db, body, headers, secret) == (
                "recorded" if delivery == "original" else "duplicate"
            )
            with pytest.raises(WebhookVerificationError):
                webhook_receiver.receive(db, body + b" ", headers, secret)
            assert db.execute("SELECT * FROM receipts").fetchall() == [
                ("validation", "job-1", "completed")
            ]


def test_webhook_failures_are_distinct_from_invalid_results():
    body = json.dumps(
        {
            "event": "validation.failed",
            "created_at": "2026-01-15T12:00:00Z",
            "data": {"vat_number": "DE999999999"},
            "meta": {"request_id": "job-X"},
            "error": {"code": "upstream_unavailable", "message": "offline"},
        }
    ).encode()
    headers = signed_webhook_headers(body, "local-secret")
    with closing(sqlite3.connect(":memory:")) as db:
        assert webhook_receiver.receive(db, body, headers, "local-secret") == "recorded"
        assert db.execute("SELECT outcome FROM receipts").fetchone() == ("failed",)


def test_webhook_test_has_no_business_effect():
    body = b'{"event":"test","created_at":"2026-01-15T12:00:00Z","data":{"message":"hello"}}'
    headers = httpx.Headers(signed_webhook_headers(body, "local"))
    with closing(sqlite3.connect(":memory:")) as db:
        assert webhook_receiver.receive(db, body, headers, "local") == "ignored"
        assert db.total_changes == 0
