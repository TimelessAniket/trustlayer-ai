import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_db
from app.models.membership import ProjectRole
from app.schemas.common import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    ErrorResponse,
    PaginatedResponse,
)
from app.schemas.project import ProjectCreate, ProjectResponse, ProjectUpdate
from app.services import authorization_service, project_service

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post(
    "",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a project",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        422: {"description": "Invalid request payload"},
    },
)
def create_project(
    payload: ProjectCreate,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectResponse:
    """Create a new TrustLayer AI project workspace and assign creator as owner."""
    project = project_service.create_project(db, payload, owner_user=current_user)
    resp = ProjectResponse.model_validate(project)
    return resp.model_copy(update={"current_user_role": ProjectRole.OWNER})


@router.get(
    "",
    response_model=PaginatedResponse[ProjectResponse],
    summary="List projects",
    responses={401: {"model": ErrorResponse, "description": "Authentication required"}},
)
def list_projects(
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[ProjectResponse]:
    """Return a paginated list of projects accessible to the authenticated user."""
    items, total = project_service.list_projects_with_roles(
        db,
        user_id=current_user.id,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse[ProjectResponse](
        items=[
            ProjectResponse.model_validate(proj).model_copy(
                update={"current_user_role": ProjectRole(role)}
            )
            for proj, role in items
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{project_id}",
    response_model=ProjectResponse,
    summary="Retrieve a project",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Project not found"},
    },
)
def get_project(
    project_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectResponse:
    """Retrieve a single project by UUID (viewer or above)."""
    access = authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.VIEWER,
    )
    return ProjectResponse.model_validate(access.project).model_copy(
        update={"current_user_role": access.role}
    )


@router.patch(
    "/{project_id}",
    response_model=ProjectResponse,
    summary="Update a project",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient project role"},
        404: {"model": ErrorResponse, "description": "Project not found"},
        422: {"description": "Invalid request payload"},
    },
)
def update_project(
    project_id: uuid.UUID,
    payload: ProjectUpdate,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectResponse:
    """Partially update an existing project (admin or owner)."""
    access = authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.ADMIN,
    )
    project = project_service.update_project(db, project_id, payload)
    return ProjectResponse.model_validate(project).model_copy(
        update={"current_user_role": access.role}
    )


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a project",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Owner role required"},
        404: {"model": ErrorResponse, "description": "Project not found"},
    },
)
def delete_project(
    project_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Delete a project and its cascading child records (owner only)."""
    authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.OWNER,
    )
    project_service.delete_project(db, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
