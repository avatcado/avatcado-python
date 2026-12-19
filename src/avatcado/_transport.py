"""Preserve the wire request without exposing tax IDs in HTTPX access logs."""

from __future__ import annotations

from typing import Optional

import httpx


class LogSafeURL(httpx.URL):
    """HTTPX logs the URL with %s. Its built-in transport reads raw_path instead."""

    def __str__(self) -> str:
        return str(httpx.URL(self, path="/", query=None))

    def __repr__(self) -> str:
        return "URL([Avatcado])"


def _wire_request(request: httpx.Request) -> httpx.Request:
    # A custom transport may rely on str(request.url), including in its own routing.
    return httpx.Request(
        request.method,
        httpx.URL(request.url),
        headers=request.headers,
        content=request.content,
        extensions=request.extensions,
    )


class _Transport(httpx.BaseTransport):
    def __init__(self, inner: httpx.BaseTransport):
        self._inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        return self._inner.handle_request(_wire_request(request))

    def close(self) -> None:
        self._inner.close()


class _AsyncTransport(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport):
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._inner.handle_async_request(_wire_request(request))

    async def aclose(self) -> None:
        await self._inner.aclose()


def wrap(transport: Optional[httpx.BaseTransport]) -> Optional[httpx.BaseTransport]:
    # Leave HTTPX's default proxy, connection pooling and certificate handling in place.
    return None if transport is None else _Transport(transport)


def wrap_async(
    transport: Optional[httpx.AsyncBaseTransport],
) -> Optional[httpx.AsyncBaseTransport]:
    return None if transport is None else _AsyncTransport(transport)
