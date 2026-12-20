from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Response payload for the API health-check endpoint."""

    status: str
    service: str
    environment: str
    version: str

