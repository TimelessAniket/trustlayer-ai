import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentAgentKey, CurrentUser, get_db
from app.core.exceptions import ForbiddenError
from app.models.membership import ProjectRole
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
from app.services import authorization_service, trace_service

router = APIRouter(prefix="/traces", tags=["traces"])


@router.post(
    "",
    response_model=TraceIngestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ingest a complete agent execution trace",
    responses={
        401: {"model": ErrorResponse, "description": "Missing or invalid API key"},
        403: {
            "model": ErrorResponse,
            "description": "Inactive agent or API-key project/agent scope mismatch",
        },
        404: {"model": ErrorResponse, "description": "Project or agent not found"},
        409: {
            "model": ErrorResponse,
            "description": "Duplicate external_trace_id for the agent",
        },
        422: {
            "model": ErrorResponse,
            "description": "Invalid payload or project-agent mismatch",
        },
        503: {"model": ErrorResponse, "description": "API-key pepper not configured"},
    },
)
def ingest_trace(
    payload: TraceIngestRequest,
    api_key: CurrentAgentKey,
    db: Annotated[Session, Depends(get_db)],
) -> TraceIngestResponse:
    """Atomically ingest a trace authorized strictly by a scoped agent ``X-API-Key``."""
    if payload.project_id != api_key.project_id or payload.agent_id != api_key.agent_id:
        raise ForbiddenError("API key is not authorized for the specified project or agent.")
    return trace_service.ingest_trace(db, payload)


@router.get(
    "",
    response_model=PaginatedResponse[TraceSummaryResponse],
    summary="List traces",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Project or agent not found"},
        422: {"model": ErrorResponse, "description": "Invalid filter parameters"},
    },
)
def list_traces(
    current_user: CurrentUser,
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
    """Retrieve a paginated list of execution trace summaries accessible to the user."""
    if project_id is not None:
        authorization_service.get_project_access(
            db,
            current_user,
            project_id,
            min_role=ProjectRole.VIEWER,
        )
    if agent_id is not None:
        authorization_service.require_agent_access(
            db,
            current_user,
            agent_id,
            min_role=ProjectRole.VIEWER,
        )
    items, total = trace_service.list_traces(
        db,
        limit=limit,
        offset=offset,
        user_id=current_user.id,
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
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Trace not found"},
    },
)
def get_trace(
    trace_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> TraceDetailResponse:
    """Retrieve full details for a single execution trace (viewer or above)."""
    authorization_service.require_trace_access(
        db,
        current_user,
        trace_id,
        min_role=ProjectRole.VIEWER,
    )
    return trace_service.get_trace_detail(db, trace_id)


@router.get(
    "/{trace_id}/spans",
    response_model=TraceSpansResponse,
    summary="Retrieve nested span tree for a trace",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Trace not found"},
    },
)
def get_trace_spans(
    trace_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> TraceSpansResponse:
    """Retrieve all spans belonging to a trace arranged as a nested hierarchy (viewer or above)."""
    authorization_service.require_trace_access(
        db,
        current_user,
        trace_id,
        min_role=ProjectRole.VIEWER,
    )
    return trace_service.get_trace_spans(db, trace_id)


@router.get(
    "/{trace_id}/llm-calls",
    response_model=PaginatedResponse[LLMCallResponse],
    summary="List LLM calls for a trace",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Trace not found"},
    },
)
def list_trace_llm_calls(
    trace_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[LLMCallResponse]:
    """Retrieve paginated LLM calls recorded across spans in a trace (viewer or above)."""
    authorization_service.require_trace_access(
        db,
        current_user,
        trace_id,
        min_role=ProjectRole.VIEWER,
    )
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
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Trace not found"},
    },
)
def list_trace_tool_calls(
    trace_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[ToolCallResponse]:
    """Retrieve paginated tool calls recorded across spans in a trace (viewer or above)."""
    authorization_service.require_trace_access(
        db,
        current_user,
        trace_id,
        min_role=ProjectRole.VIEWER,
    )
    items, total = trace_service.list_trace_tool_calls(db, trace_id, limit=limit, offset=offset)
    return PaginatedResponse[ToolCallResponse](
        items=[ToolCallResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
