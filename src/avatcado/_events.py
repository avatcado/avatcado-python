"""Verify an Avatcado callback locally and decode its authenticated envelope."""

from __future__ import annotations

import hmac
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Mapping, Optional, Union

from avatcado._base_client import decode_json
from avatcado._errors import AvatcadoError, WebhookVerificationError
from avatcado._types import (
    BatchErrorDetail,
    BatchItemMeta,
    BatchResult,
    BatchSummary,
    SourceStatus,
    VatValidationResult,
    parse_batch,
)
from avatcado._webhooks import WebhookMeta
from avatcado._wire import WireResponse, optional, required


@dataclass
class ValidationEventMeta(WebhookMeta):
    source: Optional[str] = None
    source_status: Optional[SourceStatus] = None
    cached: Optional[bool] = None
    stale: Optional[bool] = None
    cached_at: Optional[str] = None


@dataclass
class ValidationFailedData:
    vat_number: str = field(repr=False)
    requester_vat_number: Optional[str] = field(repr=False)


@dataclass
class BatchCompletedData:
    batch_id: str = field(repr=False)
    summary: BatchSummary
    results: List[BatchResult]


@dataclass
class WebhookTestData:
    message: str = field(repr=False)


@dataclass
class _Event(WireResponse):
    created_at: str
    delivery_id: Optional[str] = field(repr=False)


@dataclass
class ValidationCompleted(_Event):
    data: VatValidationResult
    meta: ValidationEventMeta
    event: Literal["validation.completed"] = field(default="validation.completed", init=False)


@dataclass
class ValidationFailed(_Event):
    data: ValidationFailedData
    meta: WebhookMeta
    error: BatchErrorDetail
    event: Literal["validation.failed"] = field(default="validation.failed", init=False)


@dataclass
class BatchCompleted(_Event):
    data: BatchCompletedData
    event: Literal["batch.completed"] = field(default="batch.completed", init=False)


@dataclass
class WebhookTest(_Event):
    data: WebhookTestData
    event: Literal["test"] = field(default="test", init=False)


@dataclass
class UnknownWebhookEvent(_Event):
    """Signed event from a newer API version. Only handle known event types."""

    event: str
    data: Dict[str, Any] = field(repr=False)


WebhookEvent = Union[
    ValidationCompleted, ValidationFailed, BatchCompleted, WebhookTest, UnknownWebhookEvent
]


def _event(payload: Dict[str, Any], delivery_id: Optional[str]) -> WebhookEvent:
    name = required(payload, "event", "Webhook")
    created = required(payload, "created_at", "Webhook")
    data = required(payload, "data", "Webhook", dict)
    if name == "test":
        test = WebhookTestData(required(data, "message", "WebhookTest"))
        return WebhookTest(created, delivery_id, test)
    if name == "batch.completed":
        results, summary = parse_batch(data)
        batch = BatchCompletedData(required(data, "batch_id", "BatchCompleted"), summary, results)
        return BatchCompleted(created, delivery_id, batch)
    if name in ("validation.completed", "validation.failed"):
        meta = required(payload, "meta", "Webhook", dict)
        job_id = required(meta, "request_id", "WebhookMeta")
        if name == "validation.completed":
            item = BatchItemMeta.from_dict(meta)
            source = ValidationEventMeta(
                job_id, item.source, item.source_status, item.cached, item.stale, item.cached_at
            )
            return ValidationCompleted(
                created, delivery_id, VatValidationResult.from_dict(data), source
            )
        error = required(payload, "error", "Webhook", dict)
        failed = ValidationFailedData(
            required(data, "vat_number", "ValidationFailed"),
            optional(data, "requester_vat_number"),
        )
        detail = BatchErrorDetail(
            required(error, "code", "ValidationFailed"),
            required(error, "message", "ValidationFailed"),
            optional(error, "vat_number"),
        )
        return ValidationFailed(created, delivery_id, failed, WebhookMeta(job_id), detail)
    return UnknownWebhookEvent(created, delivery_id, name, data)


def _invalid_signature() -> WebhookVerificationError:
    return WebhookVerificationError(
        "Invalid webhook signature or timestamp", code="invalid_webhook_signature"
    )


def _headers(headers: Mapping[str, str]) -> Dict[str, str]:
    # Accept legacy-only callbacks during migration. Do not mix incomplete header pairs.
    canonical: Dict[str, str] = {}
    legacy: Dict[str, str] = {}
    for key, value in headers.items():
        key = key.lower()
        for prefix, destination in (("x-avatcado-", canonical), ("x-vatly-", legacy)):
            if key.startswith(prefix):
                name = key[len(prefix) :]
                if name in ("timestamp", "signature", "event", "delivery-id"):
                    if name in destination or not isinstance(value, str) or "," in value:
                        raise _invalid_signature()
                    destination[name] = value
    for name in canonical.keys() & legacy.keys():
        if canonical[name] != legacy[name]:
            raise _invalid_signature()
    return canonical if canonical else legacy


def verify_webhook(
    body: bytes,
    headers: Mapping[str, str],
    secret: str,
    *,
    tolerance: int = 300,
    now: Optional[float] = None,
) -> WebhookEvent:
    """Verify a signed callback before decoding it.

    Pass the original HTTP body bytes and request headers. Times are Unix seconds.
    The tolerance can narrow the five-minute window to as little as zero seconds.
    Leave now unset except in deterministic tests. A signature authenticates the
    timestamp and body. For deduplication use a signed job or batch ID. The delivery
    ID header is unsigned and changes on deliberate replay.
    """
    if not isinstance(body, bytes):
        raise TypeError("Pass the unmodified HTTP body as bytes")
    if not isinstance(secret, str) or not secret.strip():
        raise ValueError("A webhook signing secret is required")
    if type(tolerance) is not int or not 0 <= tolerance <= 300:
        raise ValueError("tolerance must be an integer from 0 to 300 seconds")
    current = time.time() if now is None else now
    if not math.isfinite(current):
        raise ValueError("now must be finite")
    fields = _headers(headers)
    timestamp = fields.get("timestamp", "")
    supplied = fields.get("signature", "")
    if not re.fullmatch(r"0|[1-9][0-9]{0,11}", timestamp):
        raise _invalid_signature()
    if not re.fullmatch(r"sha256=[0-9a-f]{64}", supplied):
        raise _invalid_signature()
    if abs(math.floor(current) - int(timestamp)) > tolerance:
        raise WebhookVerificationError("Expired webhook timestamp", code="expired_webhook")
    mac = hmac.new(secret.encode("utf-8"), timestamp.encode("ascii") + b".", "sha256")
    mac.update(body)
    if not hmac.compare_digest(supplied, "sha256=" + mac.hexdigest()):
        raise _invalid_signature()

    try:
        payload = decode_json(body)
        event = _event(payload, fields.get("delivery-id"))
    except (AvatcadoError, ValueError, TypeError, RecursionError, OverflowError):
        pass
    else:
        if "event" in fields and fields["event"] != event.event:
            raise _invalid_signature()
        event._raw = payload
        return event
    raise WebhookVerificationError(
        "Invalid signed webhook payload", code="invalid_webhook_payload"
    )
