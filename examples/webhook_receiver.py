"""Verify raw HTTP bytes and persist one receipt per signed validation or batch ID."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from typing import Literal, Mapping

from avatcado import BatchCompleted, ValidationCompleted, ValidationFailed, verify_webhook
from avatcado.testing import signed_webhook_headers

Receipt = Literal["recorded", "duplicate", "ignored"]


def receive(
    db: sqlite3.Connection, body: bytes, headers: Mapping[str, str], secret: str
) -> Receipt:
    """Attach this handler to one account's HTTPS route with a dedicated database."""
    event = verify_webhook(body, headers, secret)
    if isinstance(event, ValidationCompleted):
        kind, job, outcome = "validation", event.meta.request_id, "completed"
    elif isinstance(event, ValidationFailed):
        kind, job, outcome = "validation", event.meta.request_id, "failed"
    elif isinstance(event, BatchCompleted):
        kind, job, outcome = "batch", event.data.batch_id, "completed"
    else:
        return "ignored"

    # Delivery IDs change on replay. The job ID inside the signed body stays the same.
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS receipts ("
            "kind TEXT NOT NULL, job TEXT NOT NULL, outcome TEXT NOT NULL, PRIMARY KEY(kind, job))"
        )
        inserted = db.execute(
            "INSERT INTO receipts VALUES (?, ?, ?) ON CONFLICT(kind, job) DO NOTHING",
            (kind, job, outcome),
        )
        # Put database changes or an outbox record in this transaction for a new job.
        return "recorded" if inserted.rowcount else "duplicate"


if __name__ == "__main__":
    fixture = (
        b'{"event":"validation.completed","created_at":"2026-01-15T12:00:00Z",'
        b'"data":{"vat_number":"DE111111111","valid":true,"country_code":"DE",'
        b'"company":null,"requested_at":"2026-01-15T12:00:00Z"},'
        b'"meta":{"request_id":"offline-job","source":"vies","source_status":"live"}}'
    )
    key = "offline-example"
    with closing(sqlite3.connect(":memory:")) as database:
        for attempt in ("original", "replay"):
            callback = signed_webhook_headers(fixture, key)
            callback["X-Avatcado-Delivery-Id"] = attempt
            print(receive(database, fixture, callback, key))
