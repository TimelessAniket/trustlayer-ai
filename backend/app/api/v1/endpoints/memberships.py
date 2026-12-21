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
from app.schemas.membership import (
    ProjectMemberAddRequest,
    ProjectMemberResponse,
    ProjectMemberRoleUpdateRequest,
)
from app.services import authorization_service, membership_service

router = APIRouter(prefix="/projects/{project_id}/members", tags=["project-members"])


@router.get(
    "",
    response_model=PaginatedResponse[ProjectMemberResponse],
    summary="List members of a project",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Project not found"},
    },
)
def list_members(
    project_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[ProjectMemberResponse]:
    """List project members (viewer or above)."""
    access = authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.VIEWER,
    )
    items, total = membership_service.list_project_members(db, access, limit=limit, offset=offset)
    return PaginatedResponse[ProjectMemberResponse](
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "",
    response_model=ProjectMemberResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add an existing user to a project",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient project role"},
        404: {"model": ErrorResponse, "description": "Project or user not found"},
        409: {"model": ErrorResponse, "description": "User is already a member"},
    },
)
def add_member(
    project_id: uuid.UUID,
    payload: ProjectMemberAddRequest,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectMemberResponse:
    """Add an existing registered user to the project (admin or owner)."""
    access = authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.ADMIN,
    )
    return membership_service.add_project_member(db, access, payload)


@router.patch(
    "/{user_id}",
    response_model=ProjectMemberResponse,
    summary="Change a project member's role",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Owner role required"},
        404: {"model": ErrorResponse, "description": "Project or member not found"},
        409: {"model": ErrorResponse, "description": "Cannot demote the last owner"},
    },
)
def update_member_role(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: ProjectMemberRoleUpdateRequest,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> ProjectMemberResponse:
    """Update a member's RBAC role (owner only; preserves last-owner invariant)."""
    access = authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.OWNER,
    )
    return membership_service.update_project_member_role(db, access, user_id, payload)


@router.delete(
    "/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a member from a project",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Owner role required"},
        404: {"model": ErrorResponse, "description": "Project or member not found"},
        409: {"model": ErrorResponse, "description": "Cannot remove the last owner"},
    },
)
def remove_member(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Remove a member from the project (owner only; preserves last-owner invariant)."""
    access = authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.OWNER,
    )
    membership_service.remove_project_member(db, access, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
