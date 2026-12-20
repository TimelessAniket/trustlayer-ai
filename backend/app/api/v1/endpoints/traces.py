import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.models.trace import TraceStatus
from app.schemas.common import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    ErrorResponse,
    PaginatedResponse,
)
from app.schemas.trace import (
    LLMCallResponse,
    ToolCallResponse,
    TraceDetailResponse,
    TraceSpansResponse,
    TraceSummaryResponse,
)
from app.schemas.trace_ingestion import TraceIngestRequest, TraceIngestResponse
from app.services import trace_service

router = APIRouter(prefix="/traces", tags=["traces"])


@router.post(
    "",
    response_model=TraceIngestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest a complete agent execution trace",
    responses={
        404: {"model": ErrorResponse, "description": "Project or agent not found"},
        409: {
            "model": ErrorResponse,
            "description": "Duplicate external_trace_id for the agent",
        },
        422: {
            "model": ErrorResponse,
            "description": "Invalid payload or project-agent mismatch",
        },
    },
)
def ingest_trace(
    payload: TraceIngestRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TraceIngestResponse:
    """Atomically ingest a framework-neutral execution trace with spans, LLM calls, and tools."""
    return trace_service.ingest_trace(db, payload)


@router.get(
    "",
    response_model=PaginatedResponse[TraceSummaryResponse],
    summary="List traces",
    responses={422: {"model": ErrorResponse, "description": "Invalid filter parameters"}},
)
def list_traces(
    db: Annotated[Session, Depends(get_db)],
    agent_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    status: TraceStatus | None = None,
    start_from: datetime | None = None,
    start_to: datetime | None = None,
    sort_by: Literal["created_at", "start_time"] = "start_time",
    sort_order: Literal["asc", "desc"] = "desc",
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[TraceSummaryResponse]:
    """Retrieve a paginated list of execution trace summaries."""
    items, total = trace_service.list_traces(
        db,
        limit=limit,
        offset=offset,
        agent_id=agent_id,
        project_id=project_id,
        status=status.value if status is not None else None,
        start_from=start_from,
        start_to=start_to,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    return PaginatedResponse[TraceSummaryResponse](
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{trace_id}",
    response_model=TraceDetailResponse,
    summary="Retrieve trace details",
    responses={404: {"model": ErrorResponse, "description": "Trace not found"}},
)
def get_trace(
    trace_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> TraceDetailResponse:
    """Retrieve full details for a single execution trace."""
    return trace_service.get_trace_detail(db, trace_id)


@router.get(
    "/{trace_id}/spans",
    response_model=TraceSpansResponse,
    summary="Retrieve nested span tree for a trace",
    responses={404: {"model": ErrorResponse, "description": "Trace not found"}},
)
def get_trace_spans(
    trace_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> TraceSpansResponse:
    """Retrieve all spans belonging to a trace arranged as a nested hierarchy."""
    return trace_service.get_trace_spans(db, trace_id)


@router.get(
    "/{trace_id}/llm-calls",
    response_model=PaginatedResponse[LLMCallResponse],
    summary="List LLM calls for a trace",
    responses={404: {"model": ErrorResponse, "description": "Trace not found"}},
)
def list_trace_llm_calls(
    trace_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[LLMCallResponse]:
    """Retrieve paginated LLM calls recorded across spans in a trace."""
    items, total = trace_service.list_trace_llm_calls(db, trace_id, limit=limit, offset=offset)
    return PaginatedResponse[LLMCallResponse](
        items=[LLMCallResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{trace_id}/tool-calls",
    response_model=PaginatedResponse[ToolCallResponse],
    summary="List tool calls for a trace",
    responses={404: {"model": ErrorResponse, "description": "Trace not found"}},
)
def list_trace_tool_calls(
    trace_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[ToolCallResponse]:
    """Retrieve paginated tool calls recorded across spans in a trace."""
    items, total = trace_service.list_trace_tool_calls(db, trace_id, limit=limit, offset=offset)
    return PaginatedResponse[ToolCallResponse](
        items=[ToolCallResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
