"""Pure abstract evaluator interface decoupled from FastAPI and SQLAlchemy."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from app.evaluation.definitions import CriterionConfig
from app.evaluation.types import CriterionResult, EvaluationCategory, RequiredEvidence


class BaseEvaluator(ABC):
    """Base contract for all deterministic and model-assisted evaluators.

    Implementations must be side-effect-free with respect to database sessions,
    HTTP requests, and FastAPI lifecycle state.
    """

    evaluator_type: str
    version: str
    category: EvaluationCategory
    allows_any_category: bool = False
    required_evidence: RequiredEvidence = RequiredEvidence()

    @abstractmethod
    def evaluate(self, evidence: Any, config: CriterionConfig) -> CriterionResult:
        """Evaluate a single criterion against read-only trace evidence."""
