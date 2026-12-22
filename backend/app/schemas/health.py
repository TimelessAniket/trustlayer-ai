from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Response payload for the API liveness endpoint."""

    status: str
    service: str
    environment: str
    version: str


class ReadinessChecks(BaseModel):
    """Dependency reachability status map."""

    database: Literal["ok", "unavailable"]
    redis: Literal["ok", "unavailable"]


class ReadinessResponse(BaseModel):
    """Response payload for the API readiness endpoint."""

    status: Literal["ready", "not_ready"]
    checks: ReadinessChecks
