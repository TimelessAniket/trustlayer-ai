from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class EvaluatorCatalogItemResponse(BaseModel):
    """Metadata describing a single registered evaluator."""

    evaluator_type: str
    version: str
    category: str
    allows_any_category: bool
    supported_categories: list[str]
    is_deterministic: bool
    is_optional: bool
    available: bool
    description: str
    required_evidence: dict[str, bool]
    params_schema: dict[str, Any]


class EvaluatorCatalogResponse(BaseModel):
    """Catalog of deterministic and optional evaluators available in TrustLayer AI."""

    total: int = Field(ge=0)
    items: list[EvaluatorCatalogItemResponse]
