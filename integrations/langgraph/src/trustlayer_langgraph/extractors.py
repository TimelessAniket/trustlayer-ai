"""Pure payload extraction and JSON-safe normalization utilities for LangGraph."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from langchain_core.messages import BaseMessage

UNKNOWN_VALUE = "unknown"
CIRCULAR_MARKER = "[CIRCULAR]"

_SAFE_REQUEST_METADATA_KEYS: tuple[str, ...] = (
    "temperature",
    "max_tokens",
    "top_p",
    "stop",
    "ls_provider",
    "ls_model_name",
    "ls_model_type",
)

_SAFE_RESPONSE_METADATA_KEYS: tuple[str, ...] = (
    "finish_reason",
    "model_name",
    "system_fingerprint",
    "id",
)


def _extract_message(message: BaseMessage, seen: set[int]) -> dict[str, Any]:
    data: dict[str, Any] = {
        "type": message.type,
        "content": _to_json_safe_recursive(message.content, seen),
    }
    name = getattr(message, "name", None)
    if isinstance(name, str) and name.strip():
        data["name"] = name.strip()
    return data


def _to_json_safe_recursive(value: Any, seen: set[int]) -> Any:
    if value is None or isinstance(value, (bool, int, str)):
        return value

    if isinstance(value, float):
        return value if math.isfinite(value) else None

    if isinstance(value, Decimal):
        return format(value, "f") if value.is_finite() else None

    if isinstance(value, UUID):
        return str(value)

    if isinstance(value, datetime):
        if value.tzinfo is not None and value.utcoffset() is not None:
            return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
        return value.isoformat()

    if isinstance(value, date):
        return value.isoformat()

    if isinstance(value, BaseMessage):
        obj_id = id(value)
        if obj_id in seen:
            return CIRCULAR_MARKER
        seen.add(obj_id)
        try:
            return _extract_message(value, seen)
        finally:
            seen.remove(obj_id)

    if isinstance(value, dict):
        obj_id = id(value)
        if obj_id in seen:
            return CIRCULAR_MARKER
        seen.add(obj_id)
        try:
            return {
                str(k): _to_json_safe_recursive(v, seen)
                for k, v in value.items()
            }
        finally:
            seen.remove(obj_id)

    if isinstance(value, (list, tuple)):
        obj_id = id(value)
        if obj_id in seen:
            return CIRCULAR_MARKER
        seen.add(obj_id)
        try:
            return [_to_json_safe_recursive(item, seen) for item in value]
        finally:
            seen.remove(obj_id)

    return {"_unserializable_type": type(value).__name__}


def to_json_safe(value: Any) -> Any:
    """Convert common Python and LangChain values into JSON-safe structures."""
    return _to_json_safe_recursive(value, set())


def normalize_tool_input(input_value: Any) -> dict[str, Any]:
    """Normalize tool input into a JSON-safe dictionary compatible with Phase 3A."""
    if input_value is None:
        return {}

    if isinstance(input_value, dict):
        converted = to_json_safe(input_value)
        assert isinstance(converted, dict)
        return converted

    if isinstance(input_value, str):
        try:
            parsed = json.loads(input_value)
        except (ValueError, TypeError):
            return {"input": input_value}
        if isinstance(parsed, dict):
            converted = to_json_safe(parsed)
            assert isinstance(converted, dict)
            return converted
        return {"input": to_json_safe(parsed)}

    return {"input": to_json_safe(input_value)}


def normalize_tool_output(output_value: Any) -> dict[str, Any] | None:
    """Normalize tool output into a JSON-safe dictionary or ``None``."""
    if output_value is None:
        return None

    if isinstance(output_value, dict):
        converted = to_json_safe(output_value)
        assert isinstance(converted, dict)
        return converted

    if isinstance(output_value, BaseMessage):
        converted = to_json_safe(output_value)
        assert isinstance(converted, dict)
        return converted

    return {"value": to_json_safe(output_value)}


def _clean_label(value: object) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned:
            return cleaned
    return None


def _non_negative_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def validate_estimated_cost(value: Any) -> Decimal | None:
    """Validate an explicitly supplied monetary cost against ``NUMERIC(12, 6)``.

    Returns ``None`` if the value is missing, not a ``Decimal``, negative,
    non-finite, or outside ``NUMERIC(12, 6)`` precision.
    """
    if not isinstance(value, Decimal):
        return None
    if not value.is_finite() or value < 0:
        return None

    normalized = value.normalize()
    _sign, digits, exponent = normalized.as_tuple()
    if not isinstance(exponent, int):
        return None
    fractional_digits = max(0, -exponent)
    integer_digits = max(1, len(digits) + exponent)
    if fractional_digits > 6 or integer_digits > 6:
        return None
    return value


def extract_provider_name(
    *,
    serialized: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
    invocation_params: dict[str, Any] | None = None,
) -> str:
    """Defensively extract an LLM provider name, returning ``'unknown'`` if absent."""
    _ = serialized
    if isinstance(metadata, dict):
        candidate = _clean_label(metadata.get("ls_provider"))
        if candidate is not None:
            return candidate

    if isinstance(invocation_params, dict):
        candidate = _clean_label(invocation_params.get("_type"))
        if candidate is not None:
            return candidate

    return UNKNOWN_VALUE


def extract_model_name(
    *,
    metadata: dict[str, Any] | None = None,
    invocation_params: dict[str, Any] | None = None,
    llm_output: dict[str, Any] | None = None,
) -> str:
    """Defensively extract an LLM model name, returning ``'unknown'`` if absent."""
    if isinstance(metadata, dict):
        candidate = _clean_label(metadata.get("ls_model_name"))
        if candidate is not None:
            return candidate

    if isinstance(invocation_params, dict):
        for key in ("model_name", "model"):
            candidate = _clean_label(invocation_params.get(key))
            if candidate is not None:
                return candidate

    if isinstance(llm_output, dict):
        for key in ("model_name", "model"):
            candidate = _clean_label(llm_output.get(key))
            if candidate is not None:
                return candidate

    return UNKNOWN_VALUE


def _extract_first_message(response: Any) -> BaseMessage | None:
    generations = getattr(response, "generations", None)
    if not isinstance(generations, (list, tuple)) or not generations:
        return None
    first_batch = generations[0]
    if not isinstance(first_batch, (list, tuple)) or not first_batch:
        return None
    message = getattr(first_batch[0], "message", None)
    return message if isinstance(message, BaseMessage) else None


def extract_token_usage(
    *,
    response: Any = None,
    llm_output: dict[str, Any] | None = None,
) -> dict[str, int | None]:
    """Extract token usage preferring ``AIMessage.usage_metadata`` over ``llm_output``."""
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None

    message = _extract_first_message(response)
    usage_meta = getattr(message, "usage_metadata", None) if message is not None else None
    if isinstance(usage_meta, dict):
        input_tokens = _non_negative_int(usage_meta.get("input_tokens"))
        output_tokens = _non_negative_int(usage_meta.get("output_tokens"))
        total_tokens = _non_negative_int(usage_meta.get("total_tokens"))
    else:
        effective_output = (
            llm_output
            if isinstance(llm_output, dict)
            else getattr(response, "llm_output", None)
        )
        token_usage = (
            effective_output.get("token_usage")
            if isinstance(effective_output, dict)
            else None
        )
        if isinstance(token_usage, dict):
            input_tokens = _non_negative_int(
                token_usage.get("input_tokens", token_usage.get("prompt_tokens"))
            )
            output_tokens = _non_negative_int(
                token_usage.get("output_tokens", token_usage.get("completion_tokens"))
            )
            total_tokens = _non_negative_int(token_usage.get("total_tokens"))

    if input_tokens is not None and output_tokens is not None:
        token_sum = input_tokens + output_tokens
        if total_tokens is None:
            total_tokens = token_sum
        elif total_tokens < token_sum:
            total_tokens = token_sum

    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
    }


def extract_request_metadata(
    *,
    metadata: dict[str, Any] | None = None,
    invocation_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract allowlisted safe request parameters without headers, keys, or prompts."""
    safe: dict[str, Any] = {}
    for source in (invocation_params, metadata):
        if not isinstance(source, dict):
            continue
        for key in _SAFE_REQUEST_METADATA_KEYS:
            if key in source and source[key] is not None:
                safe[key] = to_json_safe(source[key])
    return safe


def extract_response_metadata(
    *,
    response: Any = None,
    llm_output: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Extract allowlisted safe response metadata without raw content or secrets."""
    safe: dict[str, Any] = {}
    message = _extract_first_message(response)
    sources: list[dict[str, Any]] = []

    effective_output = (
        llm_output if isinstance(llm_output, dict) else getattr(response, "llm_output", None)
    )
    if isinstance(effective_output, dict):
        sources.append(effective_output)
    if message is not None:
        resp_meta = getattr(message, "response_metadata", None)
        if isinstance(resp_meta, dict):
            sources.append(resp_meta)

    for source in sources:
        for key in _SAFE_RESPONSE_METADATA_KEYS:
            if key in source and source[key] is not None:
                safe[key] = to_json_safe(source[key])
    return safe


@dataclass(frozen=True, slots=True)
class LLMMetadata:
    """Normalized LLM metadata extracted defensively from callback data."""

    provider: str
    model_name: str
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    estimated_cost: Decimal | None
    request_metadata: dict[str, Any]
    response_metadata: dict[str, Any]


def extract_llm_metadata(
    *,
    serialized: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
    invocation_params: dict[str, Any] | None = None,
    response: Any = None,
    llm_output: dict[str, Any] | None = None,
    estimated_cost: Any = None,
) -> LLMMetadata:
    """Build a normalized ``LLMMetadata`` object without fabricating missing values."""
    effective_output = (
        llm_output if isinstance(llm_output, dict) else getattr(response, "llm_output", None)
    )
    tokens = extract_token_usage(response=response, llm_output=effective_output)
    return LLMMetadata(
        provider=extract_provider_name(
            serialized=serialized,
            metadata=metadata,
            invocation_params=invocation_params,
        ),
        model_name=extract_model_name(
            metadata=metadata,
            invocation_params=invocation_params,
            llm_output=effective_output,
        ),
        input_tokens=tokens["input_tokens"],
        output_tokens=tokens["output_tokens"],
        total_tokens=tokens["total_tokens"],
        estimated_cost=validate_estimated_cost(estimated_cost),
        request_metadata=extract_request_metadata(
            metadata=metadata,
            invocation_params=invocation_params,
        ),
        response_metadata=extract_response_metadata(
            response=response,
            llm_output=effective_output,
        ),
    )
