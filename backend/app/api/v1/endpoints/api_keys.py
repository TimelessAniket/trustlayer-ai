import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, Settings, get_db, get_settings
from app.models.membership import ProjectRole
from app.schemas.api_key import (
    AgentAPIKeyCreateRequest,
    AgentAPIKeyCreateResponse,
    AgentAPIKeyResponse,
)
from app.schemas.common import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    ErrorResponse,
    PaginatedResponse,
)
from app.services import api_key_service, authorization_service

router = APIRouter(
    prefix="/projects/{project_id}/agents/{agent_id}/api-keys",
    tags=["agent-api-keys"],
)


@router.post(
    "",
    response_model=AgentAPIKeyCreateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a scoped API key for an agent",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient project role"},
        404: {"model": ErrorResponse, "description": "Project or agent not found"},
        422: {"model": ErrorResponse, "description": "Invalid payload"},
        503: {"model": ErrorResponse, "description": "API-key pepper not configured"},
    },
)
def create_agent_api_key(
    project_id: uuid.UUID,
    agent_id: uuid.UUID,
    payload: AgentAPIKeyCreateRequest,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AgentAPIKeyCreateResponse:
    """Create an agent-scoped ingestion API key (admin or owner).

    The plaintext ``api_key`` is returned **once** in this response only.
    """
    authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.ADMIN,
    )
    record, raw_key = api_key_service.create_agent_api_key(
        db,
        project_id=project_id,
        agent_id=agent_id,
        created_by_user_id=current_user.id,
        payload=payload,
        settings=settings,
    )
    base = AgentAPIKeyResponse.model_validate(record)
    return AgentAPIKeyCreateResponse(**base.model_dump(), api_key=raw_key)


@router.get(
    "",
    response_model=PaginatedResponse[AgentAPIKeyResponse],
    summary="List API keys for an agent",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Project or agent not found"},
    },
)
def list_agent_api_keys(
    project_id: uuid.UUID,
    agent_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[AgentAPIKeyResponse]:
    """List safe metadata for API keys scoped to an agent (viewer or above)."""
    authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.VIEWER,
    )
    items, total = api_key_service.list_agent_api_keys(
        db,
        project_id=project_id,
        agent_id=agent_id,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse[AgentAPIKeyResponse](
        items=[AgentAPIKeyResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.delete(
    "/{key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke an agent API key",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient project role"},
        404: {"model": ErrorResponse, "description": "Project, agent, or API key not found"},
    },
)
def revoke_agent_api_key(
    project_id: uuid.UUID,
    agent_id: uuid.UUID,
    key_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Idempotently revoke an agent API key (admin or owner)."""
    authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.ADMIN,
    )
    api_key_service.revoke_agent_api_key(
        db,
        project_id=project_id,
        agent_id=agent_id,
        key_id=key_id,
        revoked_by_user_id=current_user.id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
