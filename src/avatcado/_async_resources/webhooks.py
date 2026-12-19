from __future__ import annotations

from typing import Optional

import httpx

from avatcado import _webhooks as ops
from avatcado._base_client import arequest
from avatcado._config import AvatcadoConfig
from avatcado._webhooks import (
    DeliveryStatus,
    WebhookAttempt,
    WebhookConfig,
    WebhookDeleted,
    WebhookDeliveries,
    WebhookDeliveryDetail,
    WebhookResponse,
    parse_webhook,
)


class AsyncWebhooksResource:
    """Account-wide controls. Test keys can also change settings and send real callbacks."""

    def __init__(self, http: httpx.AsyncClient, config: AvatcadoConfig) -> None:
        self._http = http
        self._config = config

    async def get_config(
        self, *, request_id: Optional[str] = None
    ) -> WebhookResponse[WebhookConfig]:
        """Read the current URL, signing secret and enabled state."""
        call = ops.get_config_call(request_id)
        return parse_webhook(
            await arequest(self._http, self._config, call), WebhookConfig.from_dict
        )

    async def set_config(
        self,
        url: str,
        *,
        enabled: Optional[bool] = None,
        request_id: Optional[str] = None,
    ) -> WebhookResponse[WebhookConfig]:
        """Create or update the webhook. The API enables it when enabled is omitted."""
        call = ops.set_config_call(url, enabled, request_id)
        return parse_webhook(
            await arequest(self._http, self._config, call), WebhookConfig.from_dict
        )

    async def delete_config(
        self, *, request_id: Optional[str] = None
    ) -> WebhookResponse[WebhookDeleted]:
        """Remove the webhook configuration for this account."""
        call = ops.delete_config_call(request_id)
        return parse_webhook(
            await arequest(self._http, self._config, call), WebhookDeleted.from_dict
        )

    async def test(self, *, request_id: Optional[str] = None) -> WebhookResponse[WebhookAttempt]:
        """Send a test event to the configured endpoint and inspect data.success."""
        call = ops.test_call(request_id)
        return parse_webhook(
            await arequest(self._http, self._config, call), WebhookAttempt.from_dict
        )

    async def list_deliveries(
        self,
        *,
        limit: Optional[int] = None,
        cursor: Optional[str] = None,
        status: Optional[DeliveryStatus] = None,
        request_id: Optional[str] = None,
    ) -> WebhookResponse[WebhookDeliveries]:
        """List 1 to 50 attempts, newest first. Continue with data.next_cursor."""
        call = ops.list_deliveries_call(limit, cursor, status, request_id)
        return parse_webhook(
            await arequest(self._http, self._config, call), WebhookDeliveries.from_dict
        )

    async def get_delivery(
        self, delivery_id: str, *, request_id: Optional[str] = None
    ) -> WebhookResponse[WebhookDeliveryDetail]:
        """Read a delivery including its sensitive payload, headers and receiver response."""
        call = ops.get_delivery_call(delivery_id, request_id)
        return parse_webhook(
            await arequest(self._http, self._config, call), WebhookDeliveryDetail.from_dict
        )

    async def replay_delivery(
        self, delivery_id: str, *, request_id: Optional[str] = None
    ) -> WebhookResponse[WebhookAttempt]:
        """Send a stored event again to the currently configured URL with a new delivery ID."""
        call = ops.replay_delivery_call(delivery_id, request_id)
        return parse_webhook(
            await arequest(self._http, self._config, call), WebhookAttempt.from_dict
        )
