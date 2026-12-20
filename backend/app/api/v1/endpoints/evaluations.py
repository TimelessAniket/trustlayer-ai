import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.models.evaluation import EvaluationRunStatus
from app.schemas.common import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    ErrorResponse,
    PaginatedResponse,
)
from app.schemas.evaluation import (
    EvaluationResultResponse,
    EvaluationRunDetailResponse,
    EvaluationRunSummaryResponse,
)
from app.services import evaluation_service

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


@router.get(
    "",
    response_model=PaginatedResponse[EvaluationRunSummaryResponse],
    summary="List evaluation runs",
    responses={422: {"model": ErrorResponse, "description": "Invalid filter parameters"}},
)
def list_evaluation_runs(
    db: Annotated[Session, Depends(get_db)],
    trace_id: uuid.UUID | None = None,
    status: EvaluationRunStatus | None = None,
    metric_name: Annotated[str | None, Query(max_length=128)] = None,
    passed: bool | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    sort_order: Literal["asc", "desc"] = "desc",
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[EvaluationRunSummaryResponse]:
    """Retrieve paginated evaluation runs with trace, status, metric, and date filters."""
    items, total = evaluation_service.list_evaluation_runs(
        db,
        limit=limit,
        offset=offset,
        trace_id=trace_id,
        status=status.value if status is not None else None,
        metric_name=metric_name,
        passed=passed,
        created_from=created_from,
        created_to=created_to,
        sort_order=sort_order,
    )
    return PaginatedResponse[EvaluationRunSummaryResponse](
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{evaluation_run_id}",
    response_model=EvaluationRunDetailResponse,
    summary="Retrieve an evaluation run with metric results",
    responses={404: {"model": ErrorResponse, "description": "Evaluation run not found"}},
)
def get_evaluation_run(
    evaluation_run_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> EvaluationRunDetailResponse:
    """Retrieve an evaluation run including all metric scores and explanations."""
    return evaluation_service.get_evaluation_run_detail(db, evaluation_run_id)


@router.get(
    "/{evaluation_run_id}/results",
    response_model=PaginatedResponse[EvaluationResultResponse],
    summary="List metric results for an evaluation run",
    responses={404: {"model": ErrorResponse, "description": "Evaluation run not found"}},
)
def list_evaluation_results(
    evaluation_run_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
    metric_name: Annotated[str | None, Query(max_length=128)] = None,
    passed: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[EvaluationResultResponse]:
    """Retrieve paginated metric results for a single evaluation run."""
    items, total = evaluation_service.list_evaluation_results(
        db,
        evaluation_run_id,
        limit=limit,
        offset=offset,
        metric_name=metric_name,
        passed=passed,
    )
    return PaginatedResponse[EvaluationResultResponse](
        items=[EvaluationResultResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
