import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_db
from app.models.membership import ProjectRole
from app.schemas.agent import (
    AgentCreate,
    AgentResponse,
    AgentStatusUpdate,
    AgentSummaryResponse,
    AgentUpdate,
)
from app.schemas.common import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    ErrorResponse,
    PaginatedResponse,
)
from app.services import agent_service, authorization_service

router = APIRouter(tags=["agents"])


@router.post(
    "/projects/{project_id}/agents",
    response_model=AgentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register an agent",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient project role"},
        404: {"model": ErrorResponse, "description": "Project not found"},
        422: {"description": "Invalid request payload"},
    },
)
def create_agent(
    project_id: uuid.UUID,
    payload: AgentCreate,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> AgentResponse:
    """Register a new AI agent under the specified project (member or above)."""
    authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.MEMBER,
    )
    agent = agent_service.create_agent(db, project_id, payload)
    return AgentResponse.model_validate(agent)


@router.get(
    "/projects/{project_id}/agents",
    response_model=PaginatedResponse[AgentSummaryResponse],
    summary="List agents for a project",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Project not found"},
    },
)
def list_project_agents(
    project_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    framework: Annotated[str | None, Query(max_length=64)] = None,
    is_active: bool | None = None,
    search: Annotated[str | None, Query(max_length=255)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_LIMIT)] = DEFAULT_PAGE_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PaginatedResponse[AgentSummaryResponse]:
    """List agents belonging to a project with filtering and pagination (viewer or above)."""
    authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.VIEWER,
    )
    items, total = agent_service.list_project_agents(
        db,
        project_id,
        limit=limit,
        offset=offset,
        framework=framework,
        is_active=is_active,
        search=search,
    )
    return PaginatedResponse[AgentSummaryResponse](
        items=[AgentSummaryResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/agents/{agent_id}",
    response_model=AgentResponse,
    summary="Retrieve an agent",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Agent not found"},
    },
)
def get_agent(
    agent_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> AgentResponse:
    """Retrieve a single agent including its configuration JSON (viewer or above)."""
    agent, _ = authorization_service.require_agent_access(
        db,
        current_user,
        agent_id,
        min_role=ProjectRole.VIEWER,
    )
    return AgentResponse.model_validate(agent)


@router.patch(
    "/agents/{agent_id}",
    response_model=AgentResponse,
    summary="Update an agent",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient project role"},
        404: {"model": ErrorResponse, "description": "Agent not found"},
        422: {"description": "Invalid request payload or immutable field"},
    },
)
def update_agent(
    agent_id: uuid.UUID,
    payload: AgentUpdate,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> AgentResponse:
    """Partially update mutable fields on an existing agent (member or above)."""
    authorization_service.require_agent_access(
        db,
        current_user,
        agent_id,
        min_role=ProjectRole.MEMBER,
    )
    agent = agent_service.update_agent(db, agent_id, payload)
    return AgentResponse.model_validate(agent)


@router.patch(
    "/agents/{agent_id}/status",
    response_model=AgentResponse,
    summary="Update agent active status",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Insufficient project role"},
        404: {"model": ErrorResponse, "description": "Agent not found"},
        422: {"description": "Invalid request payload"},
    },
)
def update_agent_status(
    agent_id: uuid.UUID,
    payload: AgentStatusUpdate,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> AgentResponse:
    """Activate or deactivate an existing agent (admin or owner)."""
    authorization_service.require_agent_access(
        db,
        current_user,
        agent_id,
        min_role=ProjectRole.ADMIN,
    )
    agent = agent_service.update_agent_status(db, agent_id, payload)
    return AgentResponse.model_validate(agent)


@router.delete(
    "/agents/{agent_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an agent",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        403: {"model": ErrorResponse, "description": "Owner role required"},
        404: {"model": ErrorResponse, "description": "Agent not found"},
    },
)
def delete_agent(
    agent_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    """Delete an agent and its cascading records (owner only)."""
    authorization_service.require_agent_access(
        db,
        current_user,
        agent_id,
        min_role=ProjectRole.OWNER,
    )
    agent_service.delete_agent(db, agent_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
