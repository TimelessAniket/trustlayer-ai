import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, Settings, get_db, get_settings
from app.core.exceptions import ValidationAppError
from app.evaluation import EvaluationCategory, EvaluationStatus
from app.evaluation.judge import JudgeProvider
from app.models.evaluation import EvaluationRunStatus
from app.models.membership import ProjectRole
from app.schemas.common import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    ErrorResponse,
    PaginatedResponse,
)
from app.schemas.evaluation import (
    EvaluationResultResponse,
    EvaluationRunCreateRequest,
    EvaluationRunDetailResponse,
    EvaluationRunSummaryResponse,
)
from app.services import authorization_service, evaluation_service

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


def get_judge_provider() -> JudgeProvider | None:
    """Optional DI hook for overriding the judge provider in tests."""
    return None


@router.post(
    "",
    response_model=EvaluationRunDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Evaluate a trace using an active evaluation definition",
    responses={
        200: {"model": EvaluationRunDetailResponse, "description": "Idempotent replay"},
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient project role"},
        404: {"model": ErrorResponse, "description": "Trace or definition not found"},
        409: {
            "model": ErrorResponse,
            "description": "Idempotency key reused with a different definition",
        },
        422: {
            "model": ErrorResponse,
            "description": "Inactive definition, ownership mismatch, or invalid config",
        },
    },
)
def run_evaluation(
    payload: EvaluationRunCreateRequest,
    response: Response,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    judge_provider: Annotated[JudgeProvider | None, Depends(get_judge_provider)],
) -> EvaluationRunDetailResponse:
    """Execute an active evaluation definition against a trace (member or above)."""
    _, trace_access = authorization_service.require_trace_access(
        db,
        current_user,
        payload.trace_id,
        min_role=ProjectRole.MEMBER,
    )
    _, def_access = authorization_service.require_evaluation_definition_access(
        db,
        current_user,
        payload.definition_id,
        min_role=ProjectRole.VIEWER,
    )
    if def_access.project.id != trace_access.project.id:
        raise ValidationAppError(
            "Evaluation definition and trace must belong to the same project."
        )
    detail, replayed = evaluation_service.run_evaluation(
        db,
        payload,
        settings,
        injected_judge_provider=judge_provider,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
    return detail


@router.get(
    "",
    response_model=PaginatedResponse[EvaluationRunSummaryResponse],
    summary="List evaluation runs",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Filter resource not found"},
        422: {"model": ErrorResponse, "description": "Invalid filter parameters"},
    },
)
def list_evaluation_runs(
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    trace_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    agent_id: uuid.UUID | None = None,
    definition_id: uuid.UUID | None = None,
    status: EvaluationRunStatus | None = None,
    metric_name: Annotated[str | None, Query(max_length=128)] = None,
    passed: bool | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    sort_order: Literal["asc", "desc"] = "desc",
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[EvaluationRunSummaryResponse]:
    """Retrieve paginated evaluation runs accessible to the authenticated user."""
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
    if trace_id is not None:
        authorization_service.require_trace_access(
            db,
            current_user,
            trace_id,
            min_role=ProjectRole.VIEWER,
        )
    if definition_id is not None:
        authorization_service.require_evaluation_definition_access(
            db,
            current_user,
            definition_id,
            min_role=ProjectRole.VIEWER,
        )
    items, total = evaluation_service.list_evaluation_runs(
        db,
        limit=limit,
        offset=offset,
        user_id=current_user.id,
        trace_id=trace_id,
        project_id=project_id,
        agent_id=agent_id,
        definition_id=definition_id,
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
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Evaluation run not found"},
    },
)
def get_evaluation_run(
    evaluation_run_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> EvaluationRunDetailResponse:
    """Retrieve an evaluation run including all metric scores and explanations (viewer+)."""
    authorization_service.require_evaluation_run_access(
        db,
        current_user,
        evaluation_run_id,
        min_role=ProjectRole.VIEWER,
    )
    return evaluation_service.get_evaluation_run_detail(db, evaluation_run_id)


@router.get(
    "/{evaluation_run_id}/results",
    response_model=PaginatedResponse[EvaluationResultResponse],
    summary="List metric results for an evaluation run",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Evaluation run not found"},
    },
)
def list_evaluation_results(
    evaluation_run_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    metric_name: Annotated[str | None, Query(max_length=128)] = None,
    passed: bool | None = None,
    status: EvaluationStatus | None = None,
    category: EvaluationCategory | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[EvaluationResultResponse]:
    """Retrieve paginated metric results for a single evaluation run (viewer or above)."""
    authorization_service.require_evaluation_run_access(
        db,
        current_user,
        evaluation_run_id,
        min_role=ProjectRole.VIEWER,
    )
    items, total = evaluation_service.list_evaluation_results(
        db,
        evaluation_run_id,
        limit=limit,
        offset=offset,
        metric_name=metric_name,
        passed=passed,
        status=status.value if status is not None else None,
        category=category.value if category is not None else None,
    )
    return PaginatedResponse[EvaluationResultResponse](
        items=[EvaluationResultResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
