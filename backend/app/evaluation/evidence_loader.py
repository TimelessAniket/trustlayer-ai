"""Eager SQLAlchemy loader producing immutable ``TraceEvidence`` snapshots."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.exceptions import NotFoundError
from app.evaluation.evidence import (
    LLMCallEvidence,
    SpanEvidence,
    ToolCallEvidence,
    TraceEvidence,
    freeze_mapping,
    freeze_optional_mapping,
)
from app.models.llm_call import LLMCall
from app.models.span import Span
from app.models.tool_call import ToolCall
from app.models.trace import Trace


def load_trace_evidence(db: Session, trace_id: uuid.UUID) -> TraceEvidence:
    """Load a trace and all associated execution records without N+1 queries.

    Executes at most four SELECT queries regardless of span or call count,
    makes zero database mutations, and never logs raw trace payloads.
    """
    trace = db.scalar(
        select(Trace).options(joinedload(Trace.agent)).where(Trace.id == trace_id)
    )
    if trace is None:
        raise NotFoundError(f"Trace '{trace_id}' not found.")

    spans = list(
        db.scalars(
            select(Span)
            .where(Span.trace_id == trace_id)
            .order_by(Span.start_time.asc(), Span.id.asc())
        ).all()
    )
    span_ids = [s.id for s in spans]

    llm_calls: list[LLMCall] = []
    tool_calls: list[ToolCall] = []
    if span_ids:
        llm_calls = list(
            db.scalars(
                select(LLMCall)
                .where(LLMCall.span_id.in_(span_ids))
                .order_by(LLMCall.created_at.asc(), LLMCall.id.asc())
            ).all()
        )
        tool_calls = list(
            db.scalars(
                select(ToolCall)
                .where(ToolCall.span_id.in_(span_ids))
                .order_by(ToolCall.created_at.asc(), ToolCall.id.asc())
            ).all()
        )

    span_evidence = tuple(
        SpanEvidence(
            id=s.id,
            parent_span_id=s.parent_span_id,
            name=s.name,
            span_type=s.span_type,
            status=s.status,
            input_data=freeze_optional_mapping(s.input_data),
            output_data=freeze_optional_mapping(s.output_data),
            metadata=freeze_mapping(s.metadata_),
            start_time=s.start_time,
            end_time=s.end_time,
            latency_ms=s.latency_ms,
        )
        for s in spans
    )

    llm_evidence = tuple(
        LLMCallEvidence(
            id=lc.id,
            span_id=lc.span_id,
            provider=lc.provider,
            model_name=lc.model_name,
            input_tokens=lc.input_tokens,
            output_tokens=lc.output_tokens,
            total_tokens=lc.total_tokens,
            usage_reported=(
                lc.response_metadata["usage_reported"]
                if isinstance(lc.response_metadata, dict)
                and isinstance(lc.response_metadata.get("usage_reported"), bool)
                else None
            ),
            estimated_cost=lc.estimated_cost,
            latency_ms=lc.latency_ms,
            request_metadata=freeze_mapping(lc.request_metadata),
            response_metadata=freeze_mapping(lc.response_metadata),
            created_at=lc.created_at,
        )
        for lc in llm_calls
    )

    tool_evidence = tuple(
        ToolCallEvidence(
            id=tc.id,
            span_id=tc.span_id,
            tool_name=tc.tool_name,
            arguments=freeze_mapping(tc.arguments),
            result=freeze_optional_mapping(tc.result),
            status=tc.status,
            error_message=tc.error_message,
            latency_ms=tc.latency_ms,
            created_at=tc.created_at,
        )
        for tc in tool_calls
    )

    return TraceEvidence(
        trace_id=trace.id,
        project_id=trace.agent.project_id,
        agent_id=trace.agent_id,
        agent_name=trace.agent.name,
        agent_framework=trace.agent.framework,
        external_trace_id=trace.external_trace_id,
        status=trace.status,
        input_data=freeze_optional_mapping(trace.input_data),
        output_data=freeze_optional_mapping(trace.output_data),
        error_message=trace.error_message,
        start_time=trace.start_time,
        end_time=trace.end_time,
        total_latency_ms=trace.total_latency_ms,
        created_at=trace.created_at,
        spans=span_evidence,
        llm_calls=llm_evidence,
        tool_calls=tool_evidence,
    )
