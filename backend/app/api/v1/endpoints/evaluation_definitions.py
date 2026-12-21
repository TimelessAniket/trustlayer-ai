import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_db
from app.evaluation.definitions import EvaluationDefinitionResponse
from app.models.membership import ProjectRole
from app.schemas.common import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    ErrorResponse,
    PaginatedResponse,
)
from app.schemas.evaluation import (
    EvaluationDefinitionCreateRequest,
    EvaluationDefinitionStatusUpdate,
    EvaluationDefinitionSummaryResponse,
)
from app.services import authorization_service, evaluation_service

router = APIRouter(tags=["evaluation-definitions"])


@router.post(
    "/projects/{project_id}/evaluation-definitions",
    response_model=EvaluationDefinitionResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create an immutable versioned evaluation definition",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient project role"},
        404: {"model": ErrorResponse, "description": "Project or agent not found"},
        409: {"model": ErrorResponse, "description": "Definition name/version already exists"},
        422: {"model": ErrorResponse, "description": "Invalid payload or evaluator config"},
    },
)
def create_evaluation_definition(
    project_id: uuid.UUID,
    payload: EvaluationDefinitionCreateRequest,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> EvaluationDefinitionResponse:
    """Create a project-scoped evaluation definition version (admin or owner)."""
    authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.ADMIN,
    )
    record = evaluation_service.create_evaluation_definition(db, project_id, payload)
    return EvaluationDefinitionResponse.model_validate(record)


@router.get(
    "/projects/{project_id}/evaluation-definitions",
    response_model=PaginatedResponse[EvaluationDefinitionSummaryResponse],
    summary="List evaluation definitions for a project",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Project not found"},
    },
)
def list_evaluation_definitions(
    project_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    agent_id: uuid.UUID | None = None,
    is_active: bool | None = None,
    name: Annotated[str | None, Query(max_length=255)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[EvaluationDefinitionSummaryResponse]:
    """List paginated evaluation definitions belonging to a project (viewer or above)."""
    authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.VIEWER,
    )
    items, total = evaluation_service.list_evaluation_definitions(
        db,
        project_id,
        limit=limit,
        offset=offset,
        agent_id=agent_id,
        is_active=is_active,
        name=name,
    )
    return PaginatedResponse[EvaluationDefinitionSummaryResponse](
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/evaluation-definitions/{definition_id}",
    response_model=EvaluationDefinitionResponse,
    summary="Retrieve an evaluation definition",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Evaluation definition not found"},
    },
)
def get_evaluation_definition(
    definition_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> EvaluationDefinitionResponse:
    """Retrieve a single evaluation definition including its immutable criteria list (viewer+)."""
    record, _ = authorization_service.require_evaluation_definition_access(
        db,
        current_user,
        definition_id,
        min_role=ProjectRole.VIEWER,
    )
    return EvaluationDefinitionResponse.model_validate(record)


@router.patch(
    "/evaluation-definitions/{definition_id}/status",
    response_model=EvaluationDefinitionResponse,
    summary="Activate or deactivate an evaluation definition",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient project role"},
        404: {"model": ErrorResponse, "description": "Evaluation definition not found"},
        422: {"description": "Invalid request payload"},
    },
)
def update_evaluation_definition_status(
    definition_id: uuid.UUID,
    payload: EvaluationDefinitionStatusUpdate,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> EvaluationDefinitionResponse:
    """Toggle ``is_active`` only; criteria, name, and version remain immutable (admin or owner)."""
    authorization_service.require_evaluation_definition_access(
        db,
        current_user,
        definition_id,
        min_role=ProjectRole.ADMIN,
    )
    record = evaluation_service.update_evaluation_definition_status(
        db,
        definition_id,
        is_active=payload.is_active,
    )
    return EvaluationDefinitionResponse.model_validate(record)
