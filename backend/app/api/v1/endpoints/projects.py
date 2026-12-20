import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.schemas.common import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    ErrorResponse,
    PaginatedResponse,
)
from app.schemas.project import ProjectCreate, ProjectResponse, ProjectUpdate
from app.services import project_service

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post(
    "",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a project",
    responses={422: {"description": "Invalid request payload"}},
)
def create_project(
    payload: ProjectCreate,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectResponse:
    """Create a new TrustLayer AI project workspace."""
    project = project_service.create_project(db, payload)
    return ProjectResponse.model_validate(project)


@router.get(
    "",
    response_model=PaginatedResponse[ProjectResponse],
    summary="List projects",
)
def list_projects(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[ProjectResponse]:
    """Return a paginated list of projects ordered newest first."""
    items, total = project_service.list_projects(db, limit=limit, offset=offset)
    return PaginatedResponse[ProjectResponse](
        items=[ProjectResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{project_id}",
    response_model=ProjectResponse,
    summary="Retrieve a project",
    responses={404: {"model": ErrorResponse, "description": "Project not found"}},
)
def get_project(
    project_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectResponse:
    """Retrieve a single project by UUID."""
    project = project_service.get_project(db, project_id)
    return ProjectResponse.model_validate(project)


@router.patch(
    "/{project_id}",
    response_model=ProjectResponse,
    summary="Update a project",
    responses={
        404: {"model": ErrorResponse, "description": "Project not found"},
        422: {"description": "Invalid request payload"},
    },
)
def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectResponse:
    """Partially update an existing project."""
    project = project_service.update_project(db, project_id, payload)
    return ProjectResponse.model_validate(project)


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project",
    responses={404: {"model": ErrorResponse, "description": "Project not found"}},
)
def delete_project(
    project_id: uuid.UUID,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Delete a project and its cascading child records."""
    project_service.delete_project(db, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
