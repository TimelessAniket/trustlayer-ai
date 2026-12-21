"""Synchronous public client for instrumenting and submitting traces to TrustLayer AI."""

from __future__ import annotations

from typing import Any

import httpx

from trustlayer.config import ErrorPolicy, SDKConfig
from trustlayer.errors import TrustLayerStateError
from trustlayer.trace import TraceContext
from trustlayer.transport import HTTPTransport


class TrustLayer:
    """Synchronous TrustLayer SDK client.

    Reuses a single HTTP connection pool across traces. Call ``close()`` or use
    ``with TrustLayer(...) as client:`` when finished.
    """

    def __init__(
        self,
        api_url: str,
        project_id: str,
        agent_id: str,
        *,
        api_key: str | None = None,
        timeout: float = 10.0,
        on_error: ErrorPolicy = "log",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.config = SDKConfig(
            api_url=api_url,
            project_id=project_id,
            agent_id=agent_id,
            api_key=api_key,
            timeout=timeout,
            on_error=on_error,
        )
        self._transport = HTTPTransport(self.config, transport=transport)

    @property
    def is_closed(self) -> bool:
        return self._transport.is_closed

    def _ensure_open(self) -> None:
        if self._transport.is_closed:
            raise TrustLayerStateError("TrustLayer client is closed.")

    def trace(
        self,
        *,
        external_trace_id: str | None = None,
        input_data: dict[str, Any] | None = None,
        output_data: dict[str, Any] | None = None,
        auto_submit: bool = True,
    ) -> TraceContext:
        """Create a trace context manager that automatically submits on exit by default."""
        self._ensure_open()
        return TraceContext(
            self.config,
            external_trace_id=external_trace_id,
            input_data=input_data,
            output_data=output_data,
            transport=self._transport,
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
        """Start a trace for manual lifecycle control (call finish() and submit() or discard())."""
        self._ensure_open()
        return TraceContext(
            self.config,
            external_trace_id=external_trace_id,
            input_data=input_data,
            output_data=output_data,
            transport=self._transport,
            auto_submit=auto_submit,
        )

    def close(self) -> None:
        """Close the underlying HTTP transport."""
        self._transport.close()

    def __enter__(self) -> TrustLayer:
        self._ensure_open()
        return self

    def __exit__(self, *_exc: object) -> bool:
        self.close()
        return False
