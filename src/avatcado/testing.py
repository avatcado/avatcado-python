"""Offline helpers that exercise normal request building, parsing and error handling."""

from __future__ import annotations

import hmac
import json
import time
from collections import deque
from copy import deepcopy
from dataclasses import dataclass
from threading import Lock
from typing import Any, Deque, Dict, Mapping, Optional

import httpx

from avatcado import AsyncAvatcado, Avatcado, SourceStatus

_ORIGIN = "https://offline.invalid"
_KEY = "avat_test_offline"
_DATE = "2026-01-15T12:00:00Z"


@dataclass(repr=False)
class _Reply:
    method: str
    path: str
    payload: Mapping[str, Any]
    status_code: int
    headers: Mapping[str, str]
    query: Optional[Mapping[str, str]]
    body: Optional[Mapping[str, Any]]


class FakeTransport(httpx.MockTransport):
    """An isolated queue of expected HTTP exchanges. Unexpected requests always fail.

    Attach to either client via transport= or call client() or async_client() to
    use built-in offline credentials. Call assert_done() after the code under test.
    """

    def __init__(self) -> None:
        self._queue: Deque[_Reply] = deque()
        self._lock = Lock()
        self.call_count = 0
        super().__init__(self._respond)

    def client(self) -> Avatcado:
        return Avatcado(_KEY, base_url=_ORIGIN, transport=self, trust_env=False)

    def async_client(self) -> AsyncAvatcado:
        return AsyncAvatcado(_KEY, base_url=_ORIGIN, transport=self, trust_env=False)

    def respond(
        self,
        method: str,
        path: str,
        *,
        json: Mapping[str, Any],
        status_code: int = 200,
        headers: Optional[Mapping[str, str]] = None,
        query: Optional[Mapping[str, str]] = None,
        body: Optional[Mapping[str, Any]] = None,
    ) -> FakeTransport:
        """Queue a JSON reply. Supply query or body for exact request matching."""
        reply = _Reply(method.upper(), path, json, status_code, headers or {}, query, body)
        with self._lock:
            self._queue.append(deepcopy(reply))
        return self

    def vat(
        self,
        vat_number: str,
        *,
        valid: bool,
        source: str = "test",
        source_status: SourceStatus = "live",
        stale: bool = False,
    ) -> FakeTransport:
        """Expect one simple validation. Use respond() to match additional options."""
        cached = source_status in ("cached", "unavailable", "degraded")
        meta: Dict[str, Any] = {
            "mode": "test",
            "source": source,
            "source_status": source_status,
            "cached": cached,
            "stale": stale,
        }
        if cached:
            meta["cached_at"] = _DATE
        return self.respond(
            "GET",
            "/v1/validate",
            query={"vat_number": vat_number},
            json={
                "data": {
                    "vat_number": vat_number,
                    "country_code": vat_number[:2].upper(),
                    "valid": valid,
                    "company": None,
                    "requested_at": _DATE,
                },
                "meta": meta,
            },
        )

    def error(
        self,
        status_code: int,
        code: str,
        *,
        method: str = "GET",
        path: str = "/v1/validate",
        headers: Optional[Mapping[str, str]] = None,
    ) -> FakeTransport:
        """Queue an API error, by default for the next VAT or GST validation."""
        return self.respond(
            method,
            path,
            status_code=status_code,
            headers=headers,
            json={"error": {"code": code, "message": "Synthetic failure"}, "meta": {}},
        )

    def _respond(self, request: httpx.Request) -> httpx.Response:
        with self._lock:
            self.call_count += 1
            if not self._queue:
                raise AssertionError("Unexpected Avatcado request. No replies left")
            reply = self._queue[0]
            if request.method != reply.method or request.url.path != reply.path:
                raise AssertionError("Unexpected Avatcado operation")
            if reply.query is not None and sorted(request.url.params.multi_items()) != sorted(
                reply.query.items()
            ):
                raise AssertionError("Unexpected Avatcado query")
            if reply.body is not None and (
                not request.content or json.loads(request.content) != reply.body
            ):
                raise AssertionError("Unexpected Avatcado request body")
            self._queue.popleft()
            request_id = request.headers.get("X-Request-Id", f"offline-{self.call_count}")
        payload = deepcopy(dict(reply.payload))
        meta = payload.get("meta")
        if isinstance(meta, dict):
            request_id = meta.setdefault("request_id", request_id)
        headers = httpx.Headers(reply.headers)
        headers.setdefault("X-Request-Id", request_id)
        return httpx.Response(reply.status_code, headers=headers, json=payload)

    def assert_done(self) -> None:
        """Fail if expected requests are missing."""
        with self._lock:
            if self._queue:
                raise AssertionError(f"{len(self._queue)} unused Avatcado replies")


def signed_webhook_headers(
    body: bytes, secret: str, *, timestamp: Optional[int] = None
) -> Dict[str, str]:
    """Create test headers using a local dummy secret and the exact callback bytes."""
    seconds = str(int(time.time()) if timestamp is None else timestamp)
    digest = hmac.new(secret.encode(), seconds.encode() + b"." + body, "sha256").hexdigest()
    return {"X-Avatcado-Timestamp": seconds, "X-Avatcado-Signature": f"sha256={digest}"}
