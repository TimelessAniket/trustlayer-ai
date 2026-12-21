"""Configurable, non-mutating sensitive-data redaction for LangGraph payloads."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

REDACTED_VALUE = "[REDACTED]"
CIRCULAR_VALUE = "[CIRCULAR]"

DEFAULT_REDACT_KEYS: frozenset[str] = frozenset(
    {
        "api_key",
        "authorization",
        "password",
        "secret",
        "token",
        "access_token",
        "client_secret",
    }
)


def _validate_bool(value: object, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field_name} must be a boolean.")
    return value


def _normalize_redact_keys(keys: Iterable[str]) -> frozenset[str]:
    if isinstance(keys, (str, bytes)):
        raise ValueError("redact_keys must be an iterable of key strings, not a single string.")
    normalized: set[str] = set()
    for key in keys:
        if not isinstance(key, str):
            raise ValueError("All entries in redact_keys must be strings.")
        cleaned = key.strip().lower()
        if not cleaned:
            raise ValueError("Entries in redact_keys must not be empty or whitespace.")
        normalized.add(cleaned)
    return frozenset(normalized)


def _validate_max_string_length(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("max_string_length must be an integer greater than or equal to 1.")
    return value


@dataclass(frozen=True, slots=True)
class RedactionConfig:
    """Privacy and redaction configuration for captured LangGraph payloads.

    Safe defaults disable payload capture so prompts, responses, and tool data
    are never recorded unless a developer explicitly opts in.
    """

    capture_inputs: bool = False
    capture_outputs: bool = False
    capture_tool_arguments: bool = False
    capture_tool_results: bool = False
    redact_keys: frozenset[str] = field(default_factory=lambda: DEFAULT_REDACT_KEYS)
    max_string_length: int = 2000

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "capture_inputs",
            _validate_bool(self.capture_inputs, "capture_inputs"),
        )
        object.__setattr__(
            self,
            "capture_outputs",
            _validate_bool(self.capture_outputs, "capture_outputs"),
        )
        object.__setattr__(
            self,
            "capture_tool_arguments",
            _validate_bool(self.capture_tool_arguments, "capture_tool_arguments"),
        )
        object.__setattr__(
            self,
            "capture_tool_results",
            _validate_bool(self.capture_tool_results, "capture_tool_results"),
        )
        object.__setattr__(self, "redact_keys", _normalize_redact_keys(self.redact_keys))
        object.__setattr__(
            self,
            "max_string_length",
            _validate_max_string_length(self.max_string_length),
        )


def _redact_recursive(value: Any, config: RedactionConfig, seen: set[int]) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value

    if isinstance(value, str):
        if len(value) > config.max_string_length:
            return value[: config.max_string_length]
        return value

    if isinstance(value, dict):
        obj_id = id(value)
        if obj_id in seen:
            return CIRCULAR_VALUE
        seen.add(obj_id)
        try:
            result: dict[Any, Any] = {}
            for key, item in value.items():
                key_lower = key.lower() if isinstance(key, str) else str(key).lower()
                if key_lower in config.redact_keys:
                    result[key] = REDACTED_VALUE
                else:
                    result[key] = _redact_recursive(item, config, seen)
            return result
        finally:
            seen.remove(obj_id)

    if isinstance(value, (list, tuple)):
        obj_id = id(value)
        if obj_id in seen:
            return CIRCULAR_VALUE
        seen.add(obj_id)
        try:
            return [_redact_recursive(item, config, seen) for item in value]
        finally:
            seen.remove(obj_id)

    return value


def redact_value(value: Any, config: RedactionConfig | None = None) -> Any:
    """Return a redacted copy of ``value`` without mutating the original object."""
    effective_config = RedactionConfig() if config is None else config
    if not isinstance(effective_config, RedactionConfig):
        raise ValueError("config must be a RedactionConfig instance.")
    return _redact_recursive(value, effective_config, set())


def apply_capture_policy(
    data: dict[str, Any] | None,
    *,
    enabled: bool,
    config: RedactionConfig | None = None,
) -> dict[str, Any] | None:
    """Return redacted copy of ``data`` when capture is enabled, otherwise ``None``."""
    if not enabled or data is None:
        return None
    if not isinstance(data, dict):
        raise ValueError("data must be a dictionary or None.")
    redacted = redact_value(data, config)
    assert isinstance(redacted, dict)
    return redacted
