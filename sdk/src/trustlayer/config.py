"""SDK configuration with strict validation and normalization."""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlparse

from trustlayer.errors import TrustLayerValidationError

ErrorPolicy = Literal["raise", "log", "ignore"]
VALID_ERROR_POLICIES: tuple[ErrorPolicy, ...] = ("raise", "log", "ignore")


def _validate_api_url(value: str) -> str:
    if not isinstance(value, str):
        raise TrustLayerValidationError("api_url must be a string.")
    cleaned = value.strip()
    if not cleaned:
        raise TrustLayerValidationError("api_url must not be empty or whitespace.")
    if any(ch.isspace() for ch in cleaned):
        raise TrustLayerValidationError("api_url must not contain whitespace.")

    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        raise TrustLayerValidationError("api_url must use the http or https scheme.")
    if not parsed.netloc:
        raise TrustLayerValidationError("api_url must include a valid host.")
    if parsed.params or parsed.query or parsed.fragment:
        raise TrustLayerValidationError(
            "api_url must be a base URL without params, query string, or fragment."
        )

    return cleaned.rstrip("/")


def _validate_uuid_string(value: str, field_name: str) -> str:
    if not isinstance(value, str):
        raise TrustLayerValidationError(f"{field_name} must be a UUID string.")
    cleaned = value.strip()
    if not cleaned:
        raise TrustLayerValidationError(f"{field_name} must not be empty or whitespace.")
    try:
        parsed = uuid.UUID(cleaned)
    except ValueError as exc:
        raise TrustLayerValidationError(f"{field_name} must be a valid UUID.") from exc
    return str(parsed)


def _validate_timeout(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TrustLayerValidationError("timeout must be a positive number.")
    timeout = float(value)
    if not math.isfinite(timeout) or timeout <= 0:
        raise TrustLayerValidationError("timeout must be a finite number greater than zero.")
    return timeout


def _validate_on_error(value: str) -> ErrorPolicy:
    if not isinstance(value, str) or value not in VALID_ERROR_POLICIES:
        allowed = ", ".join(VALID_ERROR_POLICIES)
        raise TrustLayerValidationError(f"on_error must be one of: {allowed}.")
    return value  # type: ignore[return-value]


def _validate_api_key(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TrustLayerValidationError("api_key must be a string or None.")
    if not value or any(ch.isspace() for ch in value):
        raise TrustLayerValidationError(
            "api_key must not be empty or contain whitespace or control characters."
        )
    return value


@dataclass(frozen=True, slots=True)
class SDKConfig:
    """Immutable configuration for the TrustLayer Python SDK."""

    api_url: str
    project_id: str
    agent_id: str
    timeout: float = 10.0
    on_error: ErrorPolicy = "log"
    api_key: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "api_url", _validate_api_url(self.api_url))
        object.__setattr__(
            self,
            "project_id",
            _validate_uuid_string(self.project_id, "project_id"),
        )
        object.__setattr__(
            self,
            "agent_id",
            _validate_uuid_string(self.agent_id, "agent_id"),
        )
        object.__setattr__(self, "timeout", _validate_timeout(self.timeout))
        object.__setattr__(self, "on_error", _validate_on_error(self.on_error))
        object.__setattr__(self, "api_key", _validate_api_key(self.api_key))
