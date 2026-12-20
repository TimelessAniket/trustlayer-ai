from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import Settings, get_settings
from app.schemas.health import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse, summary="Service health check")
def health_check(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Return service liveness metadata.

    Phase 1 scope: reports API process availability only and does not probe
    PostgreSQL or Redis connectivity.
    """
    return HealthResponse(
        status="ok",
        service="trustlayer-ai-api",
        environment=settings.app_env,
        version=settings.app_version,
    )

