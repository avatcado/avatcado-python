from __future__ import annotations

from contextlib import suppress
from threading import Event
from types import TracebackType
from typing import Optional, Type

import httpx

from avatcado._config import AvatcadoConfig
from avatcado._resources.async_vat import VatAsyncResource
from avatcado._resources.eori import EoriResource
from avatcado._resources.rates import RatesResource
from avatcado._resources.vat import VatResource
from avatcado._resources.webhooks import WebhooksResource
from avatcado._transport import wrap


class Avatcado:
    """Synchronous client for the Avatcado VAT validation API."""

    vat: VatResource
    rates: RatesResource
    eori: EoriResource
    async_vat: VatAsyncResource

    webhooks: WebhooksResource

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        max_retry_delay: Optional[float] = None,
        transport: Optional[httpx.BaseTransport] = None,
        trust_env: bool = True,
        total_timeout: Optional[float] = None,
        cancel_event: Optional[Event] = None,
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
            api_key, base_url, timeout, max_retries, max_retry_delay, total_timeout, cancel_event
        )
        self._http = httpx.Client(
            base_url=self._config.base_url,
            timeout=self._config.timeout,
            transport=wrap(transport),
            follow_redirects=False,
            trust_env=trust_env,
        )
        self.webhooks = WebhooksResource(self._http, self._config)
        self.vat = VatResource(self._http, self._config)
        self.rates = RatesResource(self._http, self._config)
        self.eori = EoriResource(self._http, self._config)
        self.async_vat = VatAsyncResource(self._http, self._config)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Avatcado:
        return self

    def __exit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        if exc_type is None:
            self.close()
        else:
            with suppress(Exception):
                self.close()
