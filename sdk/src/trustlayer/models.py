"""Framework-independent core data models mirroring the Phase 3A ingestion contract."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from trustlayer.errors import TrustLayerValidationError


class TraceStatus(StrEnum):
    """Execution lifecycle status for a trace."""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class SpanType(StrEnum):
    """Supported execution span categories."""

    AGENT = "agent"
    LLM = "llm"
    TOOL = "tool"
    CHAIN = "chain"
    CUSTOM = "custom"


class SpanStatus(StrEnum):
    """Execution lifecycle status for a span."""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ToolCallStatus(StrEnum):
    """Execution lifecycle status for a tool invocation."""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _new_uuid_str() -> str:
    return str(uuid.uuid4())


def _validate_non_empty_str(
    value: object,
    field_name: str,
    *,
    max_length: int | None = None,
) -> str:
    if not isinstance(value, str):
        raise TrustLayerValidationError(f"{field_name} must be a string.")
    cleaned = value.strip()
    if not cleaned:
        raise TrustLayerValidationError(f"{field_name} must not be empty or whitespace.")
    if max_length is not None and len(cleaned) > max_length:
        raise TrustLayerValidationError(f"{field_name} must be at most {max_length} characters.")
    return cleaned


def _validate_optional_str(
    value: object,
    field_name: str,
    *,
    max_length: int | None = None,
) -> str | None:
    if value is None:
        return None
    return _validate_non_empty_str(value, field_name, max_length=max_length)


def _validate_uuid_str(value: object, field_name: str) -> str:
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


def _validate_enum(value: object, enum_cls: type[StrEnum], field_name: str) -> Any:
    if not isinstance(value, enum_cls):
        raise TrustLayerValidationError(
            f"{field_name} must be an instance of {enum_cls.__name__}."
        )
    return value


def _validate_tz_aware_datetime(
    value: object,
    field_name: str,
    *,
    allow_none: bool = False,
) -> datetime | None:
    if value is None and allow_none:
        return None
    if not isinstance(value, datetime):
        raise TrustLayerValidationError(f"{field_name} must be a datetime instance.")
    if value.tzinfo is None or value.utcoffset() is None:
        raise TrustLayerValidationError(
            f"{field_name} must be timezone-aware (e.g. UTC)."
        )
    return value


def _validate_dict(
    value: object,
    field_name: str,
    *,
    allow_none: bool = False,
) -> dict[str, Any] | None:
    if value is None and allow_none:
        return None
    if not isinstance(value, dict):
        raise TrustLayerValidationError(f"{field_name} must be a dictionary.")
    return value


def _validate_non_negative_int(
    value: object,
    field_name: str,
    *,
    allow_none: bool = False,
) -> int | None:
    if value is None and allow_none:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise TrustLayerValidationError(f"{field_name} must be an integer.")
    if value < 0:
        raise TrustLayerValidationError(f"{field_name} must be greater than or equal to zero.")
    return value


def _validate_estimated_cost(value: object) -> Decimal | None:
    if value is None:
        return None
    if not isinstance(value, Decimal):
        raise TrustLayerValidationError("estimated_cost must be a Decimal or None.")
    if not value.is_finite():
        raise TrustLayerValidationError("estimated_cost must be finite.")
    if value < 0:
        raise TrustLayerValidationError("estimated_cost must be greater than or equal to zero.")

    normalized = value.normalize()
    sign, digits, exponent = normalized.as_tuple()
    _ = sign
    if not isinstance(exponent, int):
        raise TrustLayerValidationError("estimated_cost must be a finite Decimal.")
    fractional_digits = max(0, -exponent)
    integer_digits = max(1, len(digits) + exponent)
    if fractional_digits > 6 or integer_digits > 6:
        raise TrustLayerValidationError(
            "estimated_cost must fit within NUMERIC(12, 6) precision."
        )
    return value


@dataclass(slots=True)
class TraceRecord:
    """In-memory representation of an agent execution trace."""

    project_id: str
    agent_id: str
    external_trace_id: str | None = None
    status: TraceStatus = TraceStatus.RUNNING
    input_data: dict[str, Any] | None = None
    output_data: dict[str, Any] | None = None
    error_message: str | None = None
    start_time: datetime = field(default_factory=_utc_now)
    end_time: datetime | None = None
    total_latency_ms: int | None = None

    def __post_init__(self) -> None:
        self.project_id = _validate_uuid_str(self.project_id, "project_id")
        self.agent_id = _validate_uuid_str(self.agent_id, "agent_id")
        self.external_trace_id = _validate_optional_str(
            self.external_trace_id,
            "external_trace_id",
            max_length=255,
        )
        self.status = _validate_enum(self.status, TraceStatus, "status")
        self.input_data = _validate_dict(self.input_data, "input_data", allow_none=True)
        self.output_data = _validate_dict(self.output_data, "output_data", allow_none=True)
        if self.error_message is not None and not isinstance(self.error_message, str):
            raise TrustLayerValidationError("error_message must be a string or None.")
        validated_start = _validate_tz_aware_datetime(self.start_time, "start_time")
        assert validated_start is not None
        self.start_time = validated_start
        self.end_time = _validate_tz_aware_datetime(self.end_time, "end_time", allow_none=True)
        if self.end_time is not None and self.end_time < self.start_time:
            raise TrustLayerValidationError(
                "end_time must be greater than or equal to start_time."
            )
        self.total_latency_ms = _validate_non_negative_int(
            self.total_latency_ms,
            "total_latency_ms",
            allow_none=True,
        )


@dataclass(slots=True)
class SpanRecord:
    """In-memory representation of a step within a trace execution tree."""

    name: str
    span_type: SpanType = SpanType.CUSTOM
    span_id: str = field(default_factory=_new_uuid_str)
    parent_span_id: str | None = None
    status: SpanStatus = SpanStatus.RUNNING
    input_data: dict[str, Any] | None = None
    output_data: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    start_time: datetime = field(default_factory=_utc_now)
    end_time: datetime | None = None
    latency_ms: int | None = None

    def __post_init__(self) -> None:
        self.name = _validate_non_empty_str(self.name, "name", max_length=255)
        self.span_type = _validate_enum(self.span_type, SpanType, "span_type")
        self.span_id = _validate_uuid_str(self.span_id, "span_id")
        if self.parent_span_id is not None:
            self.parent_span_id = _validate_uuid_str(self.parent_span_id, "parent_span_id")
            if self.parent_span_id == self.span_id:
                raise TrustLayerValidationError(
                    "parent_span_id cannot reference the span's own span_id."
                )
        self.status = _validate_enum(self.status, SpanStatus, "status")
        self.input_data = _validate_dict(self.input_data, "input_data", allow_none=True)
        self.output_data = _validate_dict(self.output_data, "output_data", allow_none=True)
        validated_metadata = _validate_dict(self.metadata, "metadata")
        assert validated_metadata is not None
        self.metadata = validated_metadata
        validated_start = _validate_tz_aware_datetime(self.start_time, "start_time")
        assert validated_start is not None
        self.start_time = validated_start
        self.end_time = _validate_tz_aware_datetime(self.end_time, "end_time", allow_none=True)
        if self.end_time is not None and self.end_time < self.start_time:
            raise TrustLayerValidationError(
                "end_time must be greater than or equal to start_time."
            )
        self.latency_ms = _validate_non_negative_int(
            self.latency_ms,
            "latency_ms",
            allow_none=True,
        )


@dataclass(slots=True)
class LLMCallRecord:
    """In-memory representation of an LLM invocation attached to a span."""

    span_id: str
    provider: str
    model_name: str
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int | None = None
    estimated_cost: Decimal | None = None
    latency_ms: int | None = None
    request_metadata: dict[str, Any] = field(default_factory=dict)
    response_metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.span_id = _validate_uuid_str(self.span_id, "span_id")
        self.provider = _validate_non_empty_str(self.provider, "provider", max_length=100)
        self.model_name = _validate_non_empty_str(self.model_name, "model_name", max_length=255)
        input_tokens = _validate_non_negative_int(self.input_tokens, "input_tokens")
        output_tokens = _validate_non_negative_int(self.output_tokens, "output_tokens")
        assert input_tokens is not None and output_tokens is not None
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.total_tokens = _validate_non_negative_int(
            self.total_tokens,
            "total_tokens",
            allow_none=True,
        )
        if self.total_tokens is not None and self.total_tokens < (
            self.input_tokens + self.output_tokens
        ):
            raise TrustLayerValidationError(
                "total_tokens must be greater than or equal to input_tokens + output_tokens."
            )
        self.estimated_cost = _validate_estimated_cost(self.estimated_cost)
        self.latency_ms = _validate_non_negative_int(
            self.latency_ms,
            "latency_ms",
            allow_none=True,
        )
        validated_req = _validate_dict(self.request_metadata, "request_metadata")
        validated_resp = _validate_dict(self.response_metadata, "response_metadata")
        assert validated_req is not None and validated_resp is not None
        self.request_metadata = validated_req
        self.response_metadata = validated_resp


@dataclass(slots=True)
class ToolCallRecord:
    """In-memory representation of a tool invocation attached to a span."""

    span_id: str
    tool_name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] | None = None
    status: ToolCallStatus = ToolCallStatus.COMPLETED
    error_message: str | None = None
    latency_ms: int | None = None

    def __post_init__(self) -> None:
        self.span_id = _validate_uuid_str(self.span_id, "span_id")
        self.tool_name = _validate_non_empty_str(self.tool_name, "tool_name", max_length=255)
        validated_args = _validate_dict(self.arguments, "arguments")
        assert validated_args is not None
        self.arguments = validated_args
        self.result = _validate_dict(self.result, "result", allow_none=True)
        self.status = _validate_enum(self.status, ToolCallStatus, "status")
        if self.error_message is not None and not isinstance(self.error_message, str):
            raise TrustLayerValidationError("error_message must be a string or None.")
        self.latency_ms = _validate_non_negative_int(
            self.latency_ms,
            "latency_ms",
            allow_none=True,
        )


@dataclass(frozen=True, slots=True)
class IngestionReceipt:
    """Immutable receipt returned after a trace is persisted by the TrustLayer API."""

    id: str
    project_id: str
    agent_id: str
    external_trace_id: str | None
    status: TraceStatus
    span_count: int
    llm_call_count: int
    tool_call_count: int
    span_id_map: dict[str, str]
    created_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", _validate_uuid_str(self.id, "id"))
        object.__setattr__(
            self,
            "project_id",
            _validate_uuid_str(self.project_id, "project_id"),
        )
        object.__setattr__(self, "agent_id", _validate_uuid_str(self.agent_id, "agent_id"))
        object.__setattr__(
            self,
            "external_trace_id",
            _validate_optional_str(
                self.external_trace_id,
                "external_trace_id",
                max_length=255,
            ),
        )
        object.__setattr__(
            self,
            "status",
            _validate_enum(self.status, TraceStatus, "status"),
        )
        for field_name in ("span_count", "llm_call_count", "tool_call_count"):
            count = _validate_non_negative_int(getattr(self, field_name), field_name)
            assert count is not None
            object.__setattr__(self, field_name, count)
        if not isinstance(self.span_id_map, dict):
            raise TrustLayerValidationError("span_id_map must be a dictionary.")
        validated_map = {
            _validate_non_empty_str(k, "span_id_map key", max_length=255): _validate_uuid_str(
                v,
                "span_id_map value",
            )
            for k, v in self.span_id_map.items()
        }
        object.__setattr__(self, "span_id_map", validated_map)
        validated_created = _validate_tz_aware_datetime(self.created_at, "created_at")
        assert validated_created is not None
        object.__setattr__(self, "created_at", validated_created)
