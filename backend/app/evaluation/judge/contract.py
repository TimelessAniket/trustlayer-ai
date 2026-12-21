"""Provider-independent contracts for optional LLM-as-judge evaluation.

No vendor SDK imports, HTTP clients, or credentials live in this module.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

from app.evaluation.evidence import freeze_mapping

MAX_OUTPUT_TOKENS = 4096
MIN_TEMPERATURE = 0.0
MAX_TEMPERATURE = 2.0


def _validate_non_empty_str(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")
    return value.strip()


def _validate_optional_non_negative_int(value: object, field_name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer or None.")
    return value


def _validate_non_negative_int(value: object, field_name: str) -> int:
    validated = _validate_optional_non_negative_int(value, field_name)
    if validated is None:
        raise ValueError(f"{field_name} must be a non-negative integer.")
    return validated


def _validate_optional_cost(value: object) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, Decimal):
        raise ValueError("estimated_cost must be a Decimal or None.")
    if not value.is_finite() or value < Decimal("0"):
        raise ValueError("estimated_cost must be finite and non-negative.")
    return value


def _validate_finite_float(
    value: object,
    field_name: str,
    *,
    min_value: float,
    max_value: float | None = None,
    strict_min: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a finite number.")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"{field_name} must be finite.")
    if strict_min and num <= min_value:
        raise ValueError(f"{field_name} must be greater than {min_value}.")
    if not strict_min and num < min_value:
        raise ValueError(f"{field_name} must be greater than or equal to {min_value}.")
    if max_value is not None and num > max_value:
        raise ValueError(f"{field_name} must be less than or equal to {max_value}.")
    return num


class JudgeProviderError(Exception):
    """Base safe error raised by ``JudgeProvider`` implementations.

    Implementations must never place API keys, headers, or raw request/response
    payloads inside exception messages.
    """

    error_code: str = "provider_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)


class JudgeCredentialsMissingError(JudgeProviderError):
    """Raised when required provider credentials or model settings are absent."""

    error_code = "judge_credentials_missing"


class JudgeTimeoutError(JudgeProviderError):
    """Raised when an external judge call exceeds its configured timeout."""

    error_code = "provider_timeout"


class JudgeRateLimitError(JudgeProviderError):
    """Raised when a judge provider rejects a call due to rate limiting."""

    error_code = "provider_rate_limit"


class JudgeUnavailableError(JudgeProviderError):
    """Raised when a judge provider is temporarily unreachable or unavailable."""

    error_code = "provider_unavailable"


class JudgeResponseError(JudgeProviderError):
    """Raised when a judge provider returns an invalid or unexpected envelope."""

    error_code = "provider_response_error"


@dataclass(frozen=True, slots=True)
class JudgeUsage:
    """Optional token usage and cost metadata reported by a judge provider.

    Missing values remain ``None`` and are never fabricated as zeros.
    """

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost: Decimal | None = None

    def __post_init__(self) -> None:
        inp = _validate_optional_non_negative_int(self.input_tokens, "input_tokens")
        out = _validate_optional_non_negative_int(self.output_tokens, "output_tokens")
        tot = _validate_optional_non_negative_int(self.total_tokens, "total_tokens")
        cost = _validate_optional_cost(self.estimated_cost)
        if inp is not None and out is not None and tot is not None and tot < inp + out:
            raise ValueError("total_tokens must be >= input_tokens + output_tokens.")
        object.__setattr__(self, "input_tokens", inp)
        object.__setattr__(self, "output_tokens", out)
        object.__setattr__(self, "total_tokens", tot)
        object.__setattr__(self, "estimated_cost", cost)

    @property
    def usage_reported(self) -> bool:
        """Return ``True`` only if the provider reported at least one token count."""
        return any(
            v is not None for v in (self.input_tokens, self.output_tokens, self.total_tokens)
        )


@dataclass(frozen=True, slots=True)
class JudgeRequest:
    """Immutable, bounded request passed to a ``JudgeProvider``."""

    rubric: str
    evidence_payload: Mapping[str, Any]
    system_instructions: str
    prompt_version: str
    timeout_seconds: float = 15.0
    temperature: float = 0.0
    max_output_tokens: int = 512

    def __post_init__(self) -> None:
        rubric = _validate_non_empty_str(self.rubric, "rubric")
        sys_inst = _validate_non_empty_str(self.system_instructions, "system_instructions")
        prompt_ver = _validate_non_empty_str(self.prompt_version, "prompt_version")
        timeout = _validate_finite_float(
            self.timeout_seconds,
            "timeout_seconds",
            min_value=0.0,
            strict_min=True,
        )
        temp = _validate_finite_float(
            self.temperature,
            "temperature",
            min_value=MIN_TEMPERATURE,
            max_value=MAX_TEMPERATURE,
        )
        if (
            isinstance(self.max_output_tokens, bool)
            or not isinstance(self.max_output_tokens, int)
            or self.max_output_tokens < 1
            or self.max_output_tokens > MAX_OUTPUT_TOKENS
        ):
            raise ValueError(
                f"max_output_tokens must be an integer between 1 and {MAX_OUTPUT_TOKENS}."
            )
        if not isinstance(self.evidence_payload, Mapping):
            raise ValueError("evidence_payload must be a mapping.")

        object.__setattr__(self, "rubric", rubric)
        object.__setattr__(self, "system_instructions", sys_inst)
        object.__setattr__(self, "prompt_version", prompt_ver)
        object.__setattr__(self, "timeout_seconds", timeout)
        object.__setattr__(self, "temperature", temp)
        object.__setattr__(self, "evidence_payload", freeze_mapping(self.evidence_payload))


@dataclass(frozen=True, slots=True)
class JudgeResponse:
    """Immutable response envelope returned by a ``JudgeProvider``."""

    provider: str
    model: str
    raw_text: str
    latency_ms: int
    usage: JudgeUsage = field(default_factory=JudgeUsage)
    provider_request_id: str | None = None

    def __post_init__(self) -> None:
        provider = _validate_non_empty_str(self.provider, "provider")
        model = _validate_non_empty_str(self.model, "model")
        if not isinstance(self.raw_text, str):
            raise ValueError("raw_text must be a string.")
        latency = _validate_non_negative_int(self.latency_ms, "latency_ms")
        if not isinstance(self.usage, JudgeUsage):
            raise ValueError("usage must be a JudgeUsage instance.")
        req_id = (
            self.provider_request_id.strip()
            if isinstance(self.provider_request_id, str) and self.provider_request_id.strip()
            else None
        )
        object.__setattr__(self, "provider", provider)
        object.__setattr__(self, "model", model)
        object.__setattr__(self, "latency_ms", latency)
        object.__setattr__(self, "provider_request_id", req_id)


@runtime_checkable
class JudgeProvider(Protocol):
    """Protocol implemented by external or mocked LLM judge providers."""

    provider_name: str
    model_name: str

    def evaluate(self, request: JudgeRequest) -> JudgeResponse:
        """Execute one bounded structured evaluation call or raise ``JudgeProviderError``."""
