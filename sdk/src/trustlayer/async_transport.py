"""Asynchronous HTTP transport for submitting traces to the TrustLayer API."""

from __future__ import annotations

from typing import Any

import httpx

from trustlayer.config import SDKConfig
from trustlayer.errors import (
    TrustLayerStateError,
    TrustLayerTransportError,
    TrustLayerValidationError,
)
from trustlayer.models import IngestionReceipt
from trustlayer.transport import TRACES_INGEST_PATH, _build_headers, _handle_response


class AsyncHTTPTransport:
    """Asynchronous HTTP transport wrapping ``httpx.AsyncClient``."""

    def __init__(
        self,
        config: SDKConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not isinstance(config, SDKConfig):
            raise TrustLayerValidationError("config must be an SDKConfig instance.")
        self.config = config
        self._client = httpx.AsyncClient(
            base_url=config.api_url,
            timeout=config.timeout,
            transport=transport,
        )
        self._closed = False

    @property
    def is_closed(self) -> bool:
        return self._closed

    async def submit_trace(self, payload: dict[str, Any]) -> IngestionReceipt:
        """Asynchronously POST a serialized trace payload to ``/api/v1/traces``."""
        if self._closed:
            raise TrustLayerStateError("Async HTTP transport is closed.")

        try:
            response = await self._client.post(
                TRACES_INGEST_PATH,
                json=payload,
                headers=_build_headers(self.config),
            )
        except httpx.TimeoutException as exc:
            raise TrustLayerTransportError(
                "Request to TrustLayer API timed out."
            ) from exc
        except httpx.RequestError as exc:
            raise TrustLayerTransportError(
                f"Failed to connect to TrustLayer API ({type(exc).__name__})."
            ) from exc

        return _handle_response(response)

    async def close(self) -> None:
        """Close the underlying async HTTP client connection pool."""
        if not self._closed:
            self._closed = True
            await self._client.aclose()

    async def __aenter__(self) -> AsyncHTTPTransport:
        return self

    async def __aexit__(self, *_exc: object) -> bool:
        await self.close()
        return False
