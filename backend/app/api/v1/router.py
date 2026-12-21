from fastapi import APIRouter

from app.api.v1.endpoints import (
    agents,
    evaluation_definitions,
    evaluations,
    health,
    projects,
    traces,
)

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(projects.router)
api_router.include_router(agents.router)
api_router.include_router(traces.router)
api_router.include_router(evaluation_definitions.router)
api_router.include_router(evaluations.router)

