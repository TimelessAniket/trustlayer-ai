from fastapi import APIRouter

from app.api.v1.endpoints import (
    agents,
    analytics,
    api_keys,
    auth,
    evaluation_definitions,
    evaluations,
    evaluators,
    health,
    memberships,
    projects,
    traces,
)

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(auth.router)
api_router.include_router(projects.router)
api_router.include_router(memberships.router)
api_router.include_router(agents.router)
api_router.include_router(analytics.router)
api_router.include_router(api_keys.router)
api_router.include_router(traces.router)
api_router.include_router(evaluation_definitions.router)
api_router.include_router(evaluations.router)
api_router.include_router(evaluators.router)

