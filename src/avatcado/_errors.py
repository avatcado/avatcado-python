from __future__ import annotations

import re
import time
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Any, Dict, List, Literal, NoReturn, Optional

if TYPE_CHECKING:
    from avatcado._types import RateLimitInfo


class AvatcadoError(Exception):
    """Base exception for all Avatcado API errors.

    ``vat_number`` and ``requester_vat_number`` echo the normalized VAT numbers from the
    failed request when the API supplies them (validation, rate-limit, upstream and
    server errors from the single-number validation endpoints, plus ``tier_insufficient``
    and ``webhook_not_configured`` from the async endpoint). They are ``None`` when the
    API rejected the request before reading it (``unauthorized``, ``forbidden``,
    ``key_revoked``), on batch-level errors, on client-side errors, when no VAT number
    was submitted, and on responses from API versions that predate these fields.

    ``eori_number`` echoes the normalized EORI number on errors from ``eori.validate()``
    and is ``None`` on every other error.

    ``retry_after`` is the number of seconds the API asks you to wait before retrying, from
    the ``Retry-After`` header. It is ``None`` when the response carried none, and on
    client-side errors.
    """

    # Preserve the explicit context fields from earlier SDKs without serializing them
    # through vars(exc), exception.args or repr(exc).
    __slots__ = (
        "request_id",
        "docs_url",
        "details",
        "vat_number",
        "requester_vat_number",
        "eori_number",
        "rate_limit",
    )

    def __init__(
        self,
        message: str,
        code: Optional[str] = None,
        status_code: int = 0,
        request_id: Optional[str] = None,
        docs_url: str = "",
        details: Optional[List[Dict[str, str]]] = None,
        vat_number: Optional[str] = None,
        requester_vat_number: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.request_id = request_id
        self.docs_url = docs_url
        self.details = details
        self.vat_number = vat_number
        self.requester_vat_number = requester_vat_number
        self.eori_number: Optional[str] = None
        self.retry_after: Optional[float] = None
        self.rate_limit: Optional[RateLimitInfo] = None

    def __str__(self) -> str:
        return self.message


class NetworkError(AvatcadoError):
    """The HTTP transport failed before the client obtained a response."""


class RequestTimeoutError(NetworkError):
    """An I/O timeout or the call budget expired."""


class RequestCancelledError(AvatcadoError):
    """A synchronous call observed its client's cancellation event."""


class ResponseError(AvatcadoError):
    """A response could not be decoded or did not match the operation."""


class WebhookVerificationError(AvatcadoError):
    """The webhook signature, timestamp or authenticated payload was invalid."""


class AuthenticationError(AvatcadoError):
    """Raised for authentication and authorization failures."""

    def __init__(
        self,
        message: str,
        code: Optional[str] = None,
        status_code: int = 0,
        request_id: Optional[str] = None,
        docs_url: str = "",
        vat_number: Optional[str] = None,
        requester_vat_number: Optional[str] = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status_code,
            request_id=request_id,
            docs_url=docs_url,
            details=None,
            vat_number=vat_number,
            requester_vat_number=requester_vat_number,
        )


class ValidationError(AvatcadoError):
    """Raised for request validation failures."""

    pass


class RateLimitError(AvatcadoError):
    """Raised when rate or burst limits are exceeded."""

    def __init__(
        self,
        message: str,
        code: Optional[str] = None,
        status_code: int = 0,
        request_id: Optional[str] = None,
        docs_url: str = "",
        retry_after: Optional[float] = None,
        vat_number: Optional[str] = None,
        requester_vat_number: Optional[str] = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status_code,
            request_id=request_id,
            docs_url=docs_url,
            details=None,
            vat_number=vat_number,
            requester_vat_number=requester_vat_number,
        )
        self.retry_after = retry_after
        self._burst_refusal = False
        self.plan: Optional[Literal["free", "pro", "business"]] = None
        self.limit: Optional[int] = None
        self.resets_at: Optional[str] = None
        self.upgrade_url: Optional[str] = None


class UpstreamError(AvatcadoError):
    """Raised when an upstream tax authority is unavailable.

    ``validation_id`` identifies the recorded failed validation attempt. The API sends it
    only for ``upstream_unavailable`` and ``upstream_member_state_unavailable``, never in
    test mode, and only when the attempt could be recorded; it is ``None`` otherwise.
    """

    def __init__(
        self,
        message: str,
        code: Optional[str] = None,
        status_code: int = 0,
        request_id: Optional[str] = None,
        docs_url: str = "",
        retry_after: Optional[float] = None,
        vat_number: Optional[str] = None,
        requester_vat_number: Optional[str] = None,
        validation_id: Optional[str] = None,
    ) -> None:
        super().__init__(
            message,
            code=code,
            status_code=status_code,
            request_id=request_id,
            docs_url=docs_url,
            details=None,
            vat_number=vat_number,
            requester_vat_number=requester_vat_number,
        )
        self.retry_after = retry_after
        self.validation_id = validation_id


def parse_retry_after(headers: Any) -> Optional[float]:
    """Read ``Retry-After`` as seconds.

    The API sends whole seconds; a proxy may send an HTTP date, which is converted to seconds
    from now. Anything else (text, a negative number, ``nan``, ``inf``) is ``None``.
    """
    raw = headers.get("retry-after") if hasattr(headers, "get") else None
    if not isinstance(raw, str) or len(raw) > 64:
        return None
    raw = raw.strip()
    if raw.isascii() and raw.isdecimal():
        return float(raw)
    if not re.fullmatch(r"[A-Za-z]{3}, [0-9]{2} [A-Za-z]{3} [0-9]{4} [0-9:]{8} GMT", raw):
        return None
    try:
        when = parsedate_to_datetime(raw)
        return max(0.0, when.timestamp() - time.time())
    except (TypeError, ValueError, OverflowError, OSError):
        return None


_AUTHENTICATION_CODES = frozenset(
    ["unauthorized", "tier_insufficient", "forbidden", "key_revoked"]
)
_VALIDATION_CODES = frozenset(
    [
        "invalid_vat_format",
        "invalid_eori_format",
        "missing_parameter",
        "validation_error",
        "invalid_json",
    ]
)
_RATE_LIMIT_CODES = frozenset(["rate_limit_exceeded", "burst_limit_exceeded"])
_UPSTREAM_CODES = frozenset(["upstream_unavailable", "upstream_member_state_unavailable"])


# The API and intermediary error text can include input, credentials and response bodies.
# Only fixed messages may flow into exception.args (also used by exception reporters).
_MESSAGES = {
    "invalid_vat_format": "Check the VAT number and country prefix.",
    "invalid_eori_format": "Check the EORI number and country prefix.",
    "invalid_json": "Send a JSON request body.",
    "validation_error": "Check the request parameters.",
    "missing_parameter": "A required request parameter is missing.",
    "unauthorized": "Check the Avatcado API key.",
    "key_revoked": "Use an active Avatcado API key.",
    "forbidden": "This API key cannot perform this operation.",
    "tier_insufficient": "The current plan does not include this operation.",
    "burst_limit_exceeded": "Too many requests. Check retry_after before trying again.",
    "rate_limit_exceeded": "The plan quota is exhausted. Check resets_at.",
    "upstream_unavailable": "The registry is unavailable. Try again later.",
    "upstream_member_state_unavailable": "VIES cannot reach the member state. Try again later.",
    "not_found": "The requested resource was not found.",
    "webhook_not_configured": "Configure and enable the webhook first.",
    "internal_error": "The API encountered an internal error.",
}


def _string(value: Any) -> Optional[str]:
    return value if isinstance(value, str) else None


def _raise_for_error(status_code: int, body: Any, headers: Any) -> NoReturn:
    envelope = body if isinstance(body, dict) else {}
    raw = envelope.get("error", envelope)
    detail = raw if isinstance(raw, dict) else {}
    meta = envelope.get("meta")
    meta = meta if isinstance(meta, dict) else {}

    code = _string(detail.get("code")) or "unknown_error"
    if not re.fullmatch(r"(?!(?:avat|vtly|whsec)_)[a-z][a-z_]{0,80}", code):
        code = "unknown_error"
    if status_code == 400 and detail.get("name") == "ZodError":
        code = "validation_error"
    message = _MESSAGES.get(code, f"Avatcado returned HTTP {status_code}.")
    error: AvatcadoError
    if code in _AUTHENTICATION_CODES or (code == "unknown_error" and status_code in (401, 403)):
        error = AuthenticationError(message)
    elif code in _VALIDATION_CODES:
        error = ValidationError(message)
    elif code in _RATE_LIMIT_CODES or (code == "unknown_error" and status_code == 429):
        error = RateLimitError(message)
        # A legacy top-level code is useful to callers, but cannot prove a write was refused.
        error._burst_refusal = (
            status_code == 429
            and code == "burst_limit_exceeded"
            and "error" in envelope
            and "data" not in envelope
            and bool((_string(detail.get("message")) or "").strip())
            and bool((_string(meta.get("request_id")) or "").strip())
        )
        plan = detail.get("plan")
        if plan in ("free", "pro", "business"):
            error.plan = plan
        limit = detail.get("limit")
        if type(limit) is int and limit >= 0:
            error.limit = limit
        error.resets_at = _string(detail.get("resets_at"))
        upgrade = _string(detail.get("upgrade_url"))
        if upgrade in (
            "https://avatcado.com/dashboard/billing",
            "https://www.avatcado.com/dashboard/billing",
        ):
            error.upgrade_url = upgrade
    elif code in _UPSTREAM_CODES:
        error = UpstreamError(message, validation_id=_string(meta.get("validation_id")))
    else:
        error = AvatcadoError(message)
    error.code = code
    error.status_code = status_code
    error.request_id = _string(meta.get("request_id")) or headers.get("x-request-id")
    docs = f"https://docs.avatcado.com/errors/{code}"
    if code in _MESSAGES and detail.get("docs_url") == docs:
        error.docs_url = docs
    error.vat_number = _string(detail.get("vat_number"))
    error.requester_vat_number = _string(detail.get("requester_vat_number"))
    error.eori_number = _string(detail.get("eori_number"))
    issues = detail.get("details")
    if isinstance(issues, list):
        error.details = [
            {"field": issue["field"], "message": issue["message"]}
            for issue in issues
            if isinstance(issue, dict)
            and isinstance(issue.get("field"), str)
            and isinstance(issue.get("message"), str)
        ]
    error.retry_after = parse_retry_after(headers)
    raise error
