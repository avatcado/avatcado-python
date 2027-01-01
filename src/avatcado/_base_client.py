from __future__ import annotations

import asyncio
import json
import random
import time
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple, TypeVar, Union

import httpx

from avatcado._config import AvatcadoConfig
from avatcado._errors import (
    AvatcadoError,
    NetworkError,
    RateLimitError,
    RequestCancelledError,
    RequestTimeoutError,
    ResponseError,
    ValidationError,
    _raise_for_error,
    parse_retry_after,
)
from avatcado._transport import LogSafeURL
from avatcado._types import RateLimitInfo
from avatcado._version import __version__
from avatcado._wire import WireResponse

T = TypeVar("T", bound=WireResponse)

_BACKOFF_BASE = 0.5
_BACKOFF_CAP = 8.0

# Module-level so tests can replace them and no test really waits.
_clock = time.monotonic
_sleep = time.sleep
_async_sleep = asyncio.sleep
_IO_ERRORS = (httpx.HTTPError, httpx.InvalidURL, OSError)


@dataclass(frozen=True, repr=False)
class Call:
    """One API request, built by ``_operations`` and sent by ``request`` / ``arequest``."""

    method: str
    path: str
    params: Optional[Dict[str, str]] = None
    json: Optional[Dict[str, Any]] = None
    request_id: Optional[str] = None


def build_headers(api_key: str, request_id: Optional[str] = None) -> Dict[str, str]:
    headers: Dict[str, str] = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": f"avatcado-python/{__version__}",
    }
    if request_id is not None:
        if (
            not request_id
            or not request_id.isascii()
            or not request_id.isprintable()
            or request_id.strip() != request_id
        ):
            raise ValidationError("Invalid request ID", code="validation_error")
        headers["X-Request-Id"] = request_id
    return headers


def parse_rate_limit(headers: httpx.Headers) -> RateLimitInfo:
    return RateLimitInfo(
        limit=_parse_int_header(headers, "x-ratelimit-limit"),
        remaining=_parse_int_header(headers, "x-ratelimit-remaining"),
        reset=headers.get("x-ratelimit-reset"),
        retry_after=parse_retry_after(headers),
        burst_limit=_parse_int_header(headers, "x-burst-limit"),
        burst_remaining=_parse_int_header(headers, "x-burst-remaining"),
    )


def _parse_int_header(headers: httpx.Headers, name: str) -> Optional[int]:
    value = headers.get(name, "")
    if value.isascii() and value.isdecimal() and len(value) <= 18:
        return int(value)
    return None


def _unique_keys(items: List[Tuple[str, Any]]) -> Dict[str, Any]:
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError("Duplicate JSON key")
    return obj


def _invalid_constant(_: str) -> None:
    raise ValueError("Non-finite JSON number")


def decode_json(raw: bytes) -> Any:
    """Reject ambiguous objects and nonstandard JSON before interpreting any fields."""
    return json.loads(
        raw.decode("utf-8"), object_pairs_hook=_unique_keys, parse_constant=_invalid_constant
    )


def _response_id(response: httpx.Response) -> Optional[str]:
    return response.headers.get("x-request-id") or response.extensions.get("avatcado.request_id")


def _attach_context(error: AvatcadoError, response: httpx.Response) -> AvatcadoError:
    error.status_code = response.status_code
    error.request_id = error.request_id or _response_id(response)
    error.rate_limit = parse_rate_limit(response.headers)
    error.retry_after = error.rate_limit.retry_after
    return error


def _check_response(
    response: httpx.Response, call: Call, interrupted: Optional[AvatcadoError]
) -> httpx.Response:
    response.extensions["avatcado.request_id"] = call.request_id
    if response.is_success:
        if interrupted is not None:
            raise _attach_context(interrupted, response)
        return response
    if response.is_redirect:
        raise _attach_context(
            ResponseError("Unexpected redirect from Avatcado", code="unexpected_redirect"),
            response,
        )
    try:
        # A partial error body cannot establish a burst refusal, even if it parses.
        body = None if interrupted is not None else decode_json(response.content)
    except (ValueError, RecursionError):
        body = None
    try:
        _raise_for_error(response.status_code, body, response.headers)
    except AvatcadoError as error:
        _attach_context(error, response)
        raise


def parse(
    response: httpx.Response,
    build: Callable[[Dict[str, Any], httpx.Response], T],
    *,
    expected_status: int = 200,
) -> T:
    """Construct a typed result. Keep rejected JSON, field values and parser errors private."""
    try:
        if response.status_code != expected_status:
            raise ResponseError("Unexpected HTTP success status", code="parse_error")
        body = decode_json(response.content)
        if not isinstance(body, dict) or "error" in body:
            raise ValueError("Expected success envelope")
        result = build(body, response)
        result._raw = body
        return result
    except AvatcadoError as error:
        _attach_context(error, response)
        raise
    except (KeyError, TypeError, AttributeError, ValueError, RecursionError, OverflowError):
        pass
    raise _attach_context(
        ResponseError("Unexpected Avatcado response", code="parse_error"), response
    )


def retry_delay(
    error: AvatcadoError, idempotent: bool, attempt: int, max_retry_delay: float
) -> Optional[float]:
    """Only a burst rejection is known to precede a write. A 503 may come from a proxy."""
    rejected = isinstance(error, RateLimitError) and error._burst_refusal
    transient = isinstance(error, NetworkError) or error.status_code in (502, 503, 504)
    if not rejected and not (idempotent and transient):
        return None

    if error.retry_after is not None:
        return error.retry_after if error.retry_after <= max_retry_delay else None
    backoff: float = min(_BACKOFF_CAP, _BACKOFF_BASE * 2 ** min(attempt, 4))
    return min(backoff / 2 + random.random() * (backoff / 2), max_retry_delay)


def _timeout(call: Call) -> RequestTimeoutError:
    return RequestTimeoutError("Request timed out", code="timeout", request_id=call.request_id)


def _transport_error(exc: Exception, call: Call) -> AvatcadoError:
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return _timeout(call)
    if isinstance(exc, (httpx.InvalidURL, httpx.DecodingError)):
        return ResponseError(
            "Invalid HTTP response", code="parse_error", request_id=call.request_id
        )
    return NetworkError(
        "Could not complete the HTTP request", code="network_error", request_id=call.request_id
    )


class _Budget:
    """Per-call state shared by sync and async retries. Client configuration stays immutable."""

    def __init__(self, config: AvatcadoConfig, call: Call):
        self.config = config
        self.call = call
        self.deadline = None if config.total_timeout is None else _clock() + config.total_timeout
        self.attempt = 0

    def remaining(self) -> Optional[float]:
        if self.config.cancel_event is not None and self.config.cancel_event.is_set():
            raise RequestCancelledError(
                "Request cancelled", code="cancelled", request_id=self.call.request_id
            )
        if self.deadline is None:
            return None
        remaining = self.deadline - _clock()
        if remaining <= 0:
            raise _timeout(self.call)
        return remaining

    def build(self, http: Union[httpx.Client, httpx.AsyncClient]) -> httpx.Request:
        remaining = self.remaining()
        timeout = self.config.timeout
        request = http.build_request(
            self.call.method,
            self.call.path,
            params=self.call.params,
            json=self.call.json,
            headers=build_headers(self.config.api_key, self.call.request_id),
            timeout=timeout if remaining is None else min(timeout, remaining),
        )
        request.url = LogSafeURL(request.url)
        return request

    def delay(self, error: AvatcadoError) -> float:
        remaining = self.remaining()
        if self.attempt >= self.config.max_retries:
            raise error
        delay = retry_delay(
            error, self.call.method == "GET", self.attempt, self.config.max_retry_delay
        )
        if delay is None or (remaining is not None and delay >= remaining):
            raise error
        self.attempt += 1
        return delay


class _BudgetedStream(httpx.SyncByteStream):
    """Check between chunks even when data keeps the HTTPX read timeout from firing."""

    def __init__(self, stream: httpx.SyncByteStream, budget: _Budget):
        self._stream = stream
        self._budget = budget

    def __iter__(self) -> Iterator[bytes]:
        for chunk in self._stream:
            self._budget.remaining()
            yield chunk

    def close(self) -> None:
        self._stream.close()


def _send(http: httpx.Client, budget: _Budget) -> Tuple[httpx.Response, Optional[AvatcadoError]]:
    response = http.send(budget.build(http), stream=True)
    try:
        budget.remaining()
        if (budget.deadline is not None or budget.config.cancel_event is not None) and isinstance(
            response.stream, httpx.SyncByteStream
        ):
            response.stream = _BudgetedStream(response.stream, budget)
        response.read()
    except BaseException as exc:
        # Cleanup must not mask cancellation or the original read error.
        with suppress(Exception):
            response.close()
        if not isinstance(exc, _IO_ERRORS):
            raise
        return response, _transport_error(exc, budget.call)
    return response, None


async def _asend(
    http: httpx.AsyncClient, budget: _Budget
) -> Tuple[httpx.Response, Optional[AvatcadoError]]:
    response = await http.send(budget.build(http), stream=True)
    try:
        await response.aread()
    except BaseException as exc:
        with suppress(Exception):
            await response.aclose()
        if not isinstance(exc, _IO_ERRORS):
            raise
        return response, _transport_error(exc, budget.call)
    return response, None


def request(http: httpx.Client, config: AvatcadoConfig, call: Call) -> httpx.Response:
    """Send an operation with bounded I/O and cooperative synchronous cancellation."""
    budget = _Budget(config, call)
    while True:
        try:
            response, interrupted = _send(http, budget)
        except _IO_ERRORS as exc:
            failure = _transport_error(exc, call)
        else:
            budget.remaining()
            try:
                return _check_response(response, call, interrupted)
            except AvatcadoError as error:
                failure = error
        delay = budget.delay(failure)
        if config.cancel_event is None:
            _sleep(delay)
        else:
            config.cancel_event.wait(delay)


async def _attempts(http: httpx.AsyncClient, budget: _Budget) -> httpx.Response:
    while True:
        try:
            response, interrupted = await _asend(http, budget)
        except _IO_ERRORS as exc:
            failure = _transport_error(exc, budget.call)
        else:
            budget.remaining()
            try:
                return _check_response(response, budget.call, interrupted)
            except AvatcadoError as error:
                failure = error
        await _async_sleep(budget.delay(failure))


async def arequest(http: httpx.AsyncClient, config: AvatcadoConfig, call: Call) -> httpx.Response:
    """Cancel HTTP or retry sleep on deadline. Preserve explicit task cancellation."""
    budget = _Budget(config, call)
    if config.total_timeout is None:
        return await _attempts(http, budget)
    try:
        return await asyncio.wait_for(_attempts(http, budget), timeout=config.total_timeout)
    except asyncio.TimeoutError:
        pass
    raise _timeout(call)
