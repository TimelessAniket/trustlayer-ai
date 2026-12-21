"""Explicit, static-safe registry mapping evaluator type strings to instances."""

from __future__ import annotations

from app.evaluation.base import BaseEvaluator


class EvaluatorRegistryError(Exception):
    """Base exception raised by ``EvaluatorRegistry``."""


class EvaluatorAlreadyRegisteredError(EvaluatorRegistryError):
    """Raised when registering an evaluator type that is already present."""


class UnknownEvaluatorError(EvaluatorRegistryError):
    """Raised when resolving an evaluator type that is not registered."""


class EvaluatorRegistry:
    """Explicit in-memory registry of evaluator instances.

    Never imports Python modules dynamically or executes arbitrary code strings.
    """

    def __init__(self) -> None:
        self._evaluators: dict[str, BaseEvaluator] = {}

    def register(self, evaluator: BaseEvaluator) -> None:
        """Register an evaluator instance under its ``evaluator_type`` identifier."""
        if not isinstance(evaluator, BaseEvaluator):
            raise TypeError("evaluator must be an instance of BaseEvaluator.")

        raw_type = getattr(evaluator, "evaluator_type", None)
        if not isinstance(raw_type, str) or not raw_type.strip():
            raise ValueError("evaluator.evaluator_type must be a non-empty string.")
        cleaned_type = raw_type.strip()

        raw_version = getattr(evaluator, "version", None)
        if not isinstance(raw_version, str) or not raw_version.strip():
            raise ValueError("evaluator.version must be a non-empty string.")

        if cleaned_type in self._evaluators:
            raise EvaluatorAlreadyRegisteredError(
                f"Evaluator type '{cleaned_type}' is already registered."
            )
        self._evaluators[cleaned_type] = evaluator

    def get(self, evaluator_type: str) -> BaseEvaluator:
        """Resolve a registered evaluator safely by type identifier."""
        if not isinstance(evaluator_type, str) or not evaluator_type.strip():
            raise UnknownEvaluatorError("evaluator_type must be a non-empty string.")
        cleaned_type = evaluator_type.strip()
        evaluator = self._evaluators.get(cleaned_type)
        if evaluator is None:
            raise UnknownEvaluatorError(f"Unknown evaluator type '{cleaned_type}'.")
        return evaluator

    def list_types(self) -> list[str]:
        """Return a sorted list of registered evaluator type identifiers."""
        return sorted(self._evaluators.keys())

    def __contains__(self, evaluator_type: object) -> bool:
        if not isinstance(evaluator_type, str):
            return False
        return evaluator_type.strip() in self._evaluators
