from __future__ import annotations

from contextlib import suppress
from types import TracebackType
from typing import Optional, Type

import httpx

from avatcado._async_resources.async_vat import AsyncVatAsyncResource
from avatcado._async_resources.eori import AsyncEoriResource
from avatcado._async_resources.rates import AsyncRatesResource
from avatcado._async_resources.vat import AsyncVatResource
from avatcado._async_resources.webhooks import AsyncWebhooksResource
from avatcado._config import AvatcadoConfig
from avatcado._transport import wrap_async


class AsyncAvatcado:
    """Asynchronous client for the Avatcado VAT validation API."""

    vat: AsyncVatResource
    rates: AsyncRatesResource
    eori: AsyncEoriResource
    async_vat: AsyncVatAsyncResource

    webhooks: AsyncWebhooksResource

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        max_retry_delay: Optional[float] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        trust_env: bool = True,
        total_timeout: Optional[float] = None,
    ) -> None:
        """Create a client that closes its HTTP transport on exit.

        The HTTPX timeout defaults to 30 seconds per I/O phase. Set total_timeout
        to budget one call including all attempts and backoff (seconds).
        Retries default to zero. A write can retry only on an explicit burst
        rejection. GET can also retry network failures, timeouts and HTTP
        502, 503 or 504. Retry-After beyond max_retry_delay (default 60 seconds)
        or the remaining budget returns the original error immediately.
        """
        self._config = AvatcadoConfig.resolve(
            api_key, base_url, timeout, max_retries, max_retry_delay, total_timeout
        )
        self._http = httpx.AsyncClient(
            base_url=self._config.base_url,
            timeout=self._config.timeout,
            transport=wrap_async(transport),
            follow_redirects=False,
            trust_env=trust_env,
        )
        self.webhooks = AsyncWebhooksResource(self._http, self._config)
        self.vat = AsyncVatResource(self._http, self._config)
        self.rates = AsyncRatesResource(self._http, self._config)
        self.eori = AsyncEoriResource(self._http, self._config)
        self.async_vat = AsyncVatAsyncResource(self._http, self._config)

    async def close(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> AsyncAvatcado:
        return self

    async def __aexit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        if exc_type is None:
            await self.close()
        else:
            with suppress(Exception):
                await self.close()
