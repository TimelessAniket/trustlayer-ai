import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from app.core.exceptions import NotFoundError, ValidationAppError
from app.models.agent import Agent
from app.models.evaluation import EvaluationRun
from app.models.llm_call import LLMCall
from app.models.span import Span
from app.models.tool_call import ToolCall
from app.models.trace import Trace
from app.schemas.trace import (
    SpanNodeResponse,
    TraceDetailResponse,
    TraceSpansResponse,
    TraceSummaryResponse,
)


def _ensure_trace_exists(db: Session, trace_id: uuid.UUID) -> None:
    exists = db.scalar(select(Trace.id).where(Trace.id == trace_id))
    if exists is None:
        raise NotFoundError(f"Trace '{trace_id}' not found.")


def list_traces(
    db: Session,
    *,
    limit: int,
    offset: int,
    agent_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    status: str | None = None,
    start_from: datetime | None = None,
    start_to: datetime | None = None,
    sort_by: Literal["created_at", "start_time"] = "start_time",
    sort_order: Literal["asc", "desc"] = "desc",
) -> tuple[list[TraceSummaryResponse], int]:
    """Return paginated, filtered trace summaries without loading JSONB I/O payloads."""
    if start_from is not None and start_to is not None and start_from > start_to:
        raise ValidationAppError("'start_from' must be less than or equal to 'start_to'.")

    conditions = []
    if agent_id is not None:
        conditions.append(Trace.agent_id == agent_id)
    if project_id is not None:
        conditions.append(Agent.project_id == project_id)
    if status is not None:
        conditions.append(Trace.status == status)
    if start_from is not None:
        conditions.append(Trace.start_time >= start_from)
    if start_to is not None:
        conditions.append(Trace.start_time <= start_to)

    count_stmt = select(func.count(Trace.id)).join(Agent, Trace.agent_id == Agent.id)
    if conditions:
        count_stmt = count_stmt.where(*conditions)
    total = db.scalar(count_stmt) or 0

    sort_column = Trace.created_at if sort_by == "created_at" else Trace.start_time
    order_clauses = (
        (sort_column.asc(), Trace.id.asc())
        if sort_order == "asc"
        else (sort_column.desc(), Trace.id.desc())
    )

    stmt = (
        select(Trace, Agent.project_id)
        .join(Agent, Trace.agent_id == Agent.id)
        .options(defer(Trace.input_data), defer(Trace.output_data))
        .order_by(*order_clauses)
        .limit(limit)
        .offset(offset)
    )
    if conditions:
        stmt = stmt.where(*conditions)

    rows = db.execute(stmt).all()
    items = [
        TraceSummaryResponse(
            id=trace.id,
            agent_id=trace.agent_id,
            project_id=proj_id,
            external_trace_id=trace.external_trace_id,
            status=trace.status,
            error_message=trace.error_message,
            start_time=trace.start_time,
            end_time=trace.end_time,
            total_latency_ms=trace.total_latency_ms,
            created_at=trace.created_at,
        )
        for trace, proj_id in rows
    ]
    return items, total


def get_trace_detail(db: Session, trace_id: uuid.UUID) -> TraceDetailResponse:
    """Retrieve a single trace with JSONB payloads and aggregate child counts."""
    span_count_sq = (
        select(func.count(Span.id))
        .where(Span.trace_id == Trace.id)
        .correlate(Trace)
        .scalar_subquery()
    )
    eval_count_sq = (
        select(func.count(EvaluationRun.id))
        .where(EvaluationRun.trace_id == Trace.id)
        .correlate(Trace)
        .scalar_subquery()
    )
    stmt = (
        select(Trace, Agent.project_id, span_count_sq, eval_count_sq)
        .join(Agent, Trace.agent_id == Agent.id)
        .where(Trace.id == trace_id)
    )
    row = db.execute(stmt).one_or_none()
    if row is None:
        raise NotFoundError(f"Trace '{trace_id}' not found.")

    trace, project_id, span_count, eval_count = row
    return TraceDetailResponse(
        id=trace.id,
        agent_id=trace.agent_id,
        project_id=project_id,
        external_trace_id=trace.external_trace_id,
        status=trace.status,
        error_message=trace.error_message,
        start_time=trace.start_time,
        end_time=trace.end_time,
        total_latency_ms=trace.total_latency_ms,
        created_at=trace.created_at,
        input_data=trace.input_data,
        output_data=trace.output_data,
        span_count=span_count or 0,
        evaluation_run_count=eval_count or 0,
    )


def get_trace_spans(db: Session, trace_id: uuid.UUID) -> TraceSpansResponse:
    """Load all spans for a trace in one query and assemble a nested hierarchy."""
    _ensure_trace_exists(db, trace_id)
    stmt = (
        select(Span)
        .where(Span.trace_id == trace_id)
        .order_by(Span.start_time.asc(), Span.id.asc())
    )
    spans = list(db.scalars(stmt).all())

    nodes_by_id: dict[uuid.UUID, SpanNodeResponse] = {
        span.id: SpanNodeResponse(
            id=span.id,
            trace_id=span.trace_id,
            parent_span_id=span.parent_span_id,
            name=span.name,
            span_type=span.span_type,
            status=span.status,
            input_data=span.input_data,
            output_data=span.output_data,
            metadata=span.metadata_,
            start_time=span.start_time,
            end_time=span.end_time,
            latency_ms=span.latency_ms,
            children=[],
        )
        for span in spans
    }

    roots: list[SpanNodeResponse] = []
    for span in spans:
        node = nodes_by_id[span.id]
        if span.parent_span_id is not None and span.parent_span_id in nodes_by_id:
            nodes_by_id[span.parent_span_id].children.append(node)
        else:
            roots.append(node)

    return TraceSpansResponse(trace_id=trace_id, total=len(spans), items=roots)


def list_trace_llm_calls(
    db: Session,
    trace_id: uuid.UUID,
    *,
    limit: int,
    offset: int,
) -> tuple[list[LLMCall], int]:
    """Return paginated LLM calls associated with any span in a trace."""
    _ensure_trace_exists(db, trace_id)
    total = (
        db.scalar(
            select(func.count(LLMCall.id))
            .join(Span, LLMCall.span_id == Span.id)
            .where(Span.trace_id == trace_id)
        )
        or 0
    )
    stmt = (
        select(LLMCall)
        .join(Span, LLMCall.span_id == Span.id)
        .where(Span.trace_id == trace_id)
        .order_by(LLMCall.created_at.asc(), LLMCall.id.asc())
        .limit(limit)
        .offset(offset)
    )
    items = list(db.scalars(stmt).all())
    return items, total


def list_trace_tool_calls(
    db: Session,
    trace_id: uuid.UUID,
    *,
    limit: int,
    offset: int,
) -> tuple[list[ToolCall], int]:
    """Return paginated tool calls associated with any span in a trace."""
    _ensure_trace_exists(db, trace_id)
    total = (
        db.scalar(
            select(func.count(ToolCall.id))
            .join(Span, ToolCall.span_id == Span.id)
            .where(Span.trace_id == trace_id)
        )
        or 0
    )
    stmt = (
        select(ToolCall)
        .join(Span, ToolCall.span_id == Span.id)
        .where(Span.trace_id == trace_id)
        .order_by(ToolCall.created_at.asc(), ToolCall.id.asc())
        .limit(limit)
        .offset(offset)
    )
    items = list(db.scalars(stmt).all())
    return items, total
