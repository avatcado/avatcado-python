"""Webhook configuration and delivery history shared by both clients."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Generic, List, Literal, Optional, TypeVar
from uuid import UUID

import httpx

from avatcado._base_client import Call, parse, parse_rate_limit
from avatcado._errors import ResponseError, ValidationError
from avatcado._types import RateLimitInfo
from avatcado._wire import WireResponse, nullable_int, optional, required

T = TypeVar("T")
DeliveryStatus = Literal["success", "failed"]


@dataclass
class WebhookMeta:
    request_id: str = field(repr=False)


@dataclass
class WebhookResponse(WireResponse, Generic[T]):
    data: T
    meta: WebhookMeta
    rate_limit: RateLimitInfo


@dataclass
class WebhookConfig:
    url: str = field(repr=False)
    signing_secret: str = field(repr=False)
    enabled: bool
    created_at: str

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> WebhookConfig:
        return cls(
            url=required(data, "url", "WebhookConfig"),
            signing_secret=required(data, "signing_secret", "WebhookConfig"),
            enabled=required(data, "enabled", "WebhookConfig", bool),
            created_at=required(data, "created_at", "WebhookConfig"),
        )


@dataclass
class WebhookDeleted:
    deleted: bool

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> WebhookDeleted:
        return cls(deleted=required(data, "deleted", "WebhookDeleted", bool))


@dataclass
class WebhookAttempt:
    """The receiver's result. The API can return 200 even if the receiver was unreachable."""

    success: bool
    status_code: Optional[int]
    duration_ms: int

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> WebhookAttempt:
        return cls(
            success=required(data, "success", "WebhookAttempt", bool),
            status_code=nullable_int(data, "status_code", "WebhookAttempt"),
            duration_ms=required(data, "duration_ms", "WebhookAttempt", int),
        )


@dataclass
class WebhookDelivery:
    """Summary of a delivery, excluding payload, headers and response body."""

    id: str = field(repr=False)
    event_type: str
    url: str = field(repr=False)
    success: bool
    response_status: Optional[int]
    duration_ms: Optional[int]
    attempt_number: int
    created_at: str


def _delivery_fields(data: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": required(data, "id", "WebhookDelivery"),
        "event_type": required(data, "event_type", "WebhookDelivery"),
        "url": required(data, "url", "WebhookDelivery"),
        "success": required(data, "success", "WebhookDelivery", bool),
        "response_status": nullable_int(data, "response_status", "WebhookDelivery"),
        "duration_ms": nullable_int(data, "duration_ms", "WebhookDelivery"),
        "attempt_number": required(data, "attempt_number", "WebhookDelivery", int),
        "created_at": required(data, "created_at", "WebhookDelivery"),
    }


@dataclass
class WebhookDeliveryDetail(WebhookDelivery):
    request_payload: Dict[str, Any] = field(repr=False)
    request_headers: Dict[str, str] = field(repr=False)
    response_body: Optional[str] = field(repr=False)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> WebhookDeliveryDetail:
        headers = required(data, "request_headers", "WebhookDeliveryDetail", dict)
        if any(not isinstance(value, str) for value in headers.values()):
            raise ResponseError("Unexpected webhook headers", code="parse_error")
        return cls(
            **_delivery_fields(data),
            request_payload=required(data, "request_payload", "WebhookDeliveryDetail", dict),
            request_headers=headers,
            response_body=optional(data, "response_body"),
        )


@dataclass
class WebhookDeliveries:
    deliveries: List[WebhookDelivery]
    has_more: bool

    @property
    def next_cursor(self) -> Optional[str]:
        if self.has_more and self.deliveries:
            return self.deliveries[-1].id
        return None

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> WebhookDeliveries:
        rows = required(data, "deliveries", "WebhookDeliveries", list)
        return cls(
            deliveries=[WebhookDelivery(**_delivery_fields(row)) for row in rows],
            has_more=required(data, "has_more", "WebhookDeliveries", bool),
        )


def parse_webhook(
    response: httpx.Response, decode: Callable[[Dict[str, Any]], T]
) -> WebhookResponse[T]:
    def build(body: Dict[str, Any], reply: httpx.Response) -> WebhookResponse[T]:
        meta = required(body, "meta", "WebhookResponse", dict)
        return WebhookResponse(
            data=decode(required(body, "data", "WebhookResponse", dict)),
            meta=WebhookMeta(request_id=required(meta, "request_id", "WebhookMeta")),
            rate_limit=parse_rate_limit(reply.headers),
        )

    return parse(response, build)


_CONFIG = "/v1/webhooks/config"
_DELIVERIES = "/v1/webhooks/deliveries"


def get_config_call(request_id: Optional[str]) -> Call:
    return Call("GET", _CONFIG, request_id=request_id)


def set_config_call(url: str, enabled: Optional[bool], request_id: Optional[str]) -> Call:
    try:
        target = httpx.URL(url)
    except (ValueError, httpx.InvalidURL):
        raise ValidationError("Invalid webhook URL", code="validation_error") from None
    if not url.startswith("https://") or not target.host or target.userinfo:
        raise ValidationError(
            "Use an HTTPS webhook URL without credentials", code="validation_error"
        )
    body: Dict[str, Any] = {"url": url}
    if enabled is not None:
        if not isinstance(enabled, bool):
            raise ValidationError("enabled must be a boolean", code="validation_error")
        body["enabled"] = enabled
    return Call("PUT", _CONFIG, json=body, request_id=request_id)


def delete_config_call(request_id: Optional[str]) -> Call:
    return Call("DELETE", _CONFIG, request_id=request_id)


def test_call(request_id: Optional[str]) -> Call:
    return Call("POST", "/v1/webhooks/test", request_id=request_id)


def _delivery_id(value: str) -> str:
    try:
        if str(UUID(value)) == value.lower():
            return value
    except (ValueError, AttributeError, TypeError):
        pass
    raise ValidationError("Expected a delivery UUID", code="validation_error")


def list_deliveries_call(
    limit: Optional[int],
    cursor: Optional[str],
    status: Optional[DeliveryStatus],
    request_id: Optional[str],
) -> Call:
    params: Dict[str, str] = {}
    if limit is not None:
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValidationError("limit must be between 1 and 50", code="validation_error")
        params["limit"] = str(limit)
    if cursor is not None:
        params["cursor"] = _delivery_id(cursor)
    if status is not None:
        if status not in ("success", "failed"):
            raise ValidationError("status must be success or failed", code="validation_error")
        params["status"] = status
    return Call("GET", _DELIVERIES, params=params, request_id=request_id)


def get_delivery_call(delivery_id: str, request_id: Optional[str]) -> Call:
    return Call("GET", f"{_DELIVERIES}/{_delivery_id(delivery_id)}", request_id=request_id)


def replay_delivery_call(delivery_id: str, request_id: Optional[str]) -> Call:
    path = f"{_DELIVERIES}/{_delivery_id(delivery_id)}/replay"
    return Call("POST", path, request_id=request_id)
