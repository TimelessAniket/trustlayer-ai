from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import CurrentUser, Settings, get_settings
from app.evaluation.catalog import build_evaluator_catalog
from app.schemas.common import ErrorResponse
from app.schemas.evaluator import EvaluatorCatalogItemResponse, EvaluatorCatalogResponse

router = APIRouter(prefix="/evaluators", tags=["evaluators"])


@router.get(
    "",
    response_model=EvaluatorCatalogResponse,
    summary="List registered evaluator metadata",
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required"},
    },
)
def list_evaluators(
    _current_user: CurrentUser,
    settings: Annotated[Settings, Depends(get_settings)],
) -> EvaluatorCatalogResponse:
    """Return authoritative metadata for built-in deterministic and optional evaluators.

    Does not expose API keys, provider base URLs, model credentials, or secrets.
    """
    raw_items = build_evaluator_catalog(settings)
    items = [EvaluatorCatalogItemResponse.model_validate(item) for item in raw_items]
    return EvaluatorCatalogResponse(total=len(items), items=items)
