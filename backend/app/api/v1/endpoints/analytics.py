import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, get_db
from app.models.membership import ProjectRole
from app.schemas.analytics import (
    AnalyticsBucket,
    ProjectAgentsMetricsResponse,
    ProjectAnalyticsSummaryResponse,
    ProjectAnalyticsTrendsResponse,
)
from app.schemas.common import ErrorResponse
from app.services import analytics_service, authorization_service

router = APIRouter(prefix="/projects/{project_id}", tags=["analytics"])


@router.get(
    "/analytics/summary",
    response_model=ProjectAnalyticsSummaryResponse,
    summary="Retrieve aggregated project analytics summary",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Project or agent not found"},
        422: {"model": ErrorResponse, "description": "Invalid date filter parameters"},
    },
)
def get_analytics_summary(
    project_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    agent_id: uuid.UUID | None = None,
    start_from: datetime | None = None,
    start_to: datetime | None = None,
) -> ProjectAnalyticsSummaryResponse:
    """Return SQL-aggregated KPIs for a project (viewer or above)."""
    authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.VIEWER,
    )
    return analytics_service.get_project_analytics_summary(
        db,
        project_id,
        agent_id=agent_id,
        start_from=start_from,
        start_to=start_to,
    )


@router.get(
    "/analytics/trends",
    response_model=ProjectAnalyticsTrendsResponse,
    summary="Retrieve UTC time-bucketed project analytics trends",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Project or agent not found"},
        422: {"model": ErrorResponse, "description": "Invalid filter parameters"},
    },
)
def get_analytics_trends(
    project_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    bucket: AnalyticsBucket = "day",
    agent_id: uuid.UUID | None = None,
    start_from: datetime | None = None,
    start_to: datetime | None = None,
) -> ProjectAnalyticsTrendsResponse:
    """Return ordered populated UTC trend buckets for a project (viewer or above)."""
    authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.VIEWER,
    )
    return analytics_service.get_project_analytics_trends(
        db,
        project_id,
        bucket=bucket,
        agent_id=agent_id,
        start_from=start_from,
        start_to=start_to,
    )


@router.get(
    "/agents/metrics",
    response_model=ProjectAgentsMetricsResponse,
    summary="Retrieve per-agent trace performance metrics",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
        404: {"model": ErrorResponse, "description": "Project not found"},
        422: {"model": ErrorResponse, "description": "Invalid date filter parameters"},
    },
)
def get_agents_metrics(
    project_id: uuid.UUID,
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
    start_from: datetime | None = None,
    start_to: datetime | None = None,
) -> ProjectAgentsMetricsResponse:
    """Return rollup metrics for every agent in a project, including zero-trace agents."""
    authorization_service.get_project_access(
        db,
        current_user,
        project_id,
        min_role=ProjectRole.VIEWER,
    )
    return analytics_service.get_project_agents_metrics(
        db,
        project_id,
        start_from=start_from,
        start_to=start_to,
    )
