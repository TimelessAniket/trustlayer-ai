"""Asynchronous public client for instrumenting and submitting traces to TrustLayer AI."""

from __future__ import annotations

from typing import Any

import httpx

from trustlayer.async_transport import AsyncHTTPTransport
from trustlayer.config import ErrorPolicy, SDKConfig
from trustlayer.errors import TrustLayerStateError
from trustlayer.trace import TraceContext


class AsyncTrustLayer:
    """Asynchronous TrustLayer SDK client backed by ``httpx.AsyncClient``."""

    def __init__(
        self,
        api_url: str,
        project_id: str,
        agent_id: str,
        *,
        api_key: str | None = None,
        timeout: float = 10.0,
        on_error: ErrorPolicy = "log",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = SDKConfig(
            api_url=api_url,
            project_id=project_id,
            agent_id=agent_id,
            api_key=api_key,
            timeout=timeout,
            on_error=on_error,
        )
        self._transport = AsyncHTTPTransport(self.config, transport=transport)

    @property
    def is_closed(self) -> bool:
        return self._transport.is_closed

    def _ensure_open(self) -> None:
        if self._transport.is_closed:
            raise TrustLayerStateError("AsyncTrustLayer client is closed.")

    def trace(
        self,
        *,
        external_trace_id: str | None = None,
        input_data: dict[str, Any] | None = None,
        output_data: dict[str, Any] | None = None,
        auto_submit: bool = True,
    ) -> TraceContext:
        """Create an async trace context manager that auto-submits on exit by default."""
        self._ensure_open()
        return TraceContext(
            self.config,
            external_trace_id=external_trace_id,
            input_data=input_data,
            output_data=output_data,
            async_transport=self._transport,
            auto_submit=auto_submit,
        )

    def start_trace(
        self,
        *,
        external_trace_id: str | None = None,
        input_data: dict[str, Any] | None = None,
        output_data: dict[str, Any] | None = None,
        auto_submit: bool = False,
    ) -> TraceContext:
        """Start a trace for manual async control (call finish() and await asubmit())."""
        self._ensure_open()
        return TraceContext(
            self.config,
            external_trace_id=external_trace_id,
            input_data=input_data,
            output_data=output_data,
            async_transport=self._transport,
            auto_submit=auto_submit,
        )

    async def close(self) -> None:
        """Asynchronously close the underlying HTTP transport."""
        await self._transport.close()

    async def __aenter__(self) -> AsyncTrustLayer:
        self._ensure_open()
        return self

    async def __aexit__(self, *_exc: object) -> bool:
        await self.close()
        return False
