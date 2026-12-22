from typing import Annotated

import redis
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text

from app.api.deps import Settings, get_settings
from app.db.session import get_engine
from app.schemas.health import HealthResponse, ReadinessChecks, ReadinessResponse

router = APIRouter()

_PROBE_TIMEOUT_SECONDS = 2
_DB_STATEMENT_TIMEOUT_MS = _PROBE_TIMEOUT_SECONDS * 1000


def _check_database() -> bool:
    """Probe PostgreSQL reachability with a bounded timeout and clean release."""
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text(f"SET LOCAL statement_timeout = {_DB_STATEMENT_TIMEOUT_MS}"))
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def _check_redis(redis_url: str) -> bool:
    """Probe Redis reachability with bounded timeouts and deterministic close."""
    if not redis_url:
        return False
    client = None
    try:
        client = redis.Redis.from_url(
            redis_url,
            socket_connect_timeout=_PROBE_TIMEOUT_SECONDS,
            socket_timeout=_PROBE_TIMEOUT_SECONDS,
        )
        return bool(client.ping())
    except Exception:
        return False
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


@router.get("/health", response_model=HealthResponse, summary="Service liveness check")
def health_check(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    """Return service liveness metadata without probing external dependencies."""
    return HealthResponse(
        status="ok",
        service="trustlayer-ai-api",
        environment=settings.app_env,
        version=settings.app_version,
    )


@router.get(
    "/health/ready",
    response_model=ReadinessResponse,
    summary="Service readiness check",
    responses={503: {"model": ReadinessResponse, "description": "Dependency unavailable"}},
)
def readiness_check(
    response: Response,
    settings: Annotated[Settings, Depends(get_settings)],
) -> ReadinessResponse:
    """Verify PostgreSQL and Redis connectivity without exposing internal details."""
    db_ok = _check_database()
    redis_ok = _check_redis(settings.redis_url)
    ready = db_ok and redis_ok

    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return ReadinessResponse(
        status="ready" if ready else "not_ready",
        checks=ReadinessChecks(
            database="ok" if db_ok else "unavailable",
            redis="ok" if redis_ok else "unavailable",
        ),
    )
