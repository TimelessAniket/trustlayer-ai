"""Synchronous HTTP transport for submitting traces to the TrustLayer API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from trustlayer.config import SDKConfig
from trustlayer.errors import (
    TrustLayerAPIError,
    TrustLayerConflictError,
    TrustLayerStateError,
    TrustLayerTransportError,
    TrustLayerValidationError,
)
from trustlayer.models import IngestionReceipt, TraceStatus

TRACES_INGEST_PATH = "/api/v1/traces"
API_KEY_HEADER = "X-API-Key"
MAX_ERROR_DETAIL_LENGTH = 500


def _build_headers(config: SDKConfig) -> dict[str, str]:
    if config.api_key is None:
        return {}
    return {API_KEY_HEADER: config.api_key}


def _truncate(value: str) -> str:
    if len(value) > MAX_ERROR_DETAIL_LENGTH:
        return value[:MAX_ERROR_DETAIL_LENGTH]
    return value


def _extract_safe_error(response: httpx.Response) -> tuple[str, str]:
    """Extract a safe error code and detail message without exposing raw payloads."""
    status = response.status_code
    fallback_detail = f"Request failed with HTTP status {status}."
    fallback_code = "api_error"

    try:
        body = response.json()
    except ValueError:
        return fallback_code, fallback_detail

    if not isinstance(body, dict):
        return fallback_code, fallback_detail

    raw_code = body.get("code")
    code = (
        raw_code
        if isinstance(raw_code, str) and raw_code.strip()
        else ("validation_error" if status == 422 else fallback_code)
    )

    raw_detail = body.get("detail")
    if isinstance(raw_detail, str) and raw_detail.strip():
        return code, _truncate(raw_detail.strip())

    # FastAPI RequestValidationError emits a list of dicts; extract safe field+msg only.
    if isinstance(raw_detail, list) and raw_detail:
        messages: list[str] = []
        for item in raw_detail[:5]:
            if not isinstance(item, dict):
                continue
            loc = item.get("loc")
            msg = item.get("msg")
            if isinstance(msg, str) and msg.strip():
                if isinstance(loc, list) and loc:
                    loc_str = ".".join(str(part) for part in loc)
                    messages.append(f"{loc_str}: {msg.strip()}")
                else:
                    messages.append(msg.strip())
        if messages:
            return code, _truncate("; ".join(messages))

    return code, fallback_detail


def _parse_receipt(response: httpx.Response) -> IngestionReceipt:
    try:
        data = response.json()
    except ValueError as exc:
        raise TrustLayerAPIError(
            "Invalid JSON response body received from TrustLayer API.",
            status_code=response.status_code,
            code="invalid_response",
        ) from exc

    if not isinstance(data, dict):
        raise TrustLayerAPIError(
            "Unexpected response structure received from TrustLayer API.",
            status_code=response.status_code,
            code="invalid_response",
        )

    try:
        raw_created_at = data["created_at"]
        if not isinstance(raw_created_at, str):
            raise TypeError("created_at must be a string.")
        created_at = datetime.fromisoformat(raw_created_at.replace("Z", "+00:00"))
        status = TraceStatus(data["status"])
        return IngestionReceipt(
            id=data["id"],
            project_id=data["project_id"],
            agent_id=data["agent_id"],
            external_trace_id=data.get("external_trace_id"),
            status=status,
            span_count=data["span_count"],
            llm_call_count=data["llm_call_count"],
            tool_call_count=data["tool_call_count"],
            span_id_map=data["span_id_map"],
            created_at=created_at,
        )
    except (KeyError, TypeError, ValueError, TrustLayerValidationError) as exc:
        raise TrustLayerAPIError(
            "Invalid ingestion receipt received from TrustLayer API.",
            status_code=response.status_code,
            code="invalid_response",
        ) from exc


def _handle_response(response: httpx.Response) -> IngestionReceipt:
    """Validate response status and parse receipt or raise mapped SDK error."""
    if response.status_code in (200, 201):
        return _parse_receipt(response)

    code, detail = _extract_safe_error(response)
    if response.status_code == 409:
        raise TrustLayerConflictError(detail, code=code)
    raise TrustLayerAPIError(detail, status_code=response.status_code, code=code)


class HTTPTransport:
    """Synchronous HTTP transport wrapping ``httpx.Client``."""

    def __init__(
        self,
        config: SDKConfig,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not isinstance(config, SDKConfig):
            raise TrustLayerValidationError("config must be an SDKConfig instance.")
        self.config = config
        self._client = httpx.Client(
            base_url=config.api_url,
            timeout=config.timeout,
            transport=transport,
        )
        self._closed = False

    @property
    def is_closed(self) -> bool:
        return self._closed

    def submit_trace(self, payload: dict[str, Any]) -> IngestionReceipt:
        """POST a serialized trace payload to ``/api/v1/traces``."""
        if self._closed:
            raise TrustLayerStateError("HTTP transport is closed.")

        try:
            response = self._client.post(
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

    def close(self) -> None:
        """Close the underlying HTTP client connection pool."""
        if not self._closed:
            self._closed = True
            self._client.close()

    def __enter__(self) -> HTTPTransport:
        return self

    def __exit__(self, *_exc: object) -> bool:
        self.close()
        return False
