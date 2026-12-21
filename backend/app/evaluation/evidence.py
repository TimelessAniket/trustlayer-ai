"""Deeply immutable trace evidence snapshot passed to evaluation criteria.

All ORM objects are decoupled before evaluation begins so evaluators receive
only read-only, predictable Python structures and never touch a database
session or mutate shared JSON payloads.

Missing or uncaptured payloads (e.g. ``input_data=None``, ``output_data=None``,
``result=None``) remain ``None`` rather than being replaced with synthetic empty
values, preserving the distinction between unavailable and genuinely empty data.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Any
from uuid import UUID


def freeze_value(value: Any) -> Any:
    """Recursively convert mutable JSON containers into read-only structures."""
    if isinstance(value, Mapping):
        return MappingProxyType({str(k): freeze_value(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(freeze_value(item) for item in value)
    if isinstance(value, tuple):
        return tuple(freeze_value(item) for item in value)
    return value


def freeze_mapping(value: Mapping[str, Any] | None) -> Mapping[str, Any]:
    """Return a deeply read-only mapping (empty proxy if ``value`` is ``None``)."""
    if value is None:
        return MappingProxyType({})
    frozen = freeze_value(value)
    assert isinstance(frozen, MappingProxyType)
    return frozen


def freeze_optional_mapping(value: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """Preserve ``None`` when unavailable, otherwise return a deeply read-only mapping."""
    if value is None:
        return None
    frozen = freeze_value(value)
    assert isinstance(frozen, MappingProxyType)
    return frozen


@dataclass(frozen=True, slots=True)
class SpanEvidence:
    """Immutable snapshot of a single execution span."""

    id: UUID
    parent_span_id: UUID | None
    name: str
    span_type: str
    status: str
    input_data: Mapping[str, Any] | None
    output_data: Mapping[str, Any] | None
    metadata: Mapping[str, Any]
    start_time: datetime
    end_time: datetime | None
    latency_ms: int | None


@dataclass(frozen=True, slots=True)
class LLMCallEvidence:
    """Immutable snapshot of a single recorded LLM invocation.

    ``usage_reported`` preserves the boolean flag from
    ``response_metadata["usage_reported"]`` when present, or ``None`` if the
    producer did not supply it.
    """

    id: UUID
    span_id: UUID
    provider: str
    model_name: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    usage_reported: bool | None
    estimated_cost: Decimal | None
    latency_ms: int | None
    request_metadata: Mapping[str, Any]
    response_metadata: Mapping[str, Any]
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ToolCallEvidence:
    """Immutable snapshot of a single recorded tool invocation."""

    id: UUID
    span_id: UUID
    tool_name: str
    arguments: Mapping[str, Any]
    result: Mapping[str, Any] | None
    status: str
    error_message: str | None
    latency_ms: int | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class TraceEvidence:
    """Immutable end-to-end execution snapshot for evaluating one trace."""

    trace_id: UUID
    project_id: UUID
    agent_id: UUID
    agent_name: str
    agent_framework: str
    external_trace_id: str | None
    status: str
    input_data: Mapping[str, Any] | None
    output_data: Mapping[str, Any] | None
    error_message: str | None
    start_time: datetime
    end_time: datetime | None
    total_latency_ms: int | None
    created_at: datetime
    spans: tuple[SpanEvidence, ...]
    llm_calls: tuple[LLMCallEvidence, ...]
    tool_calls: tuple[ToolCallEvidence, ...]
