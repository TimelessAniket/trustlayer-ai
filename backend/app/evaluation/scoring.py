"""Pure, deterministic Decimal-based scoring and aggregation utilities."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal

from app.evaluation.types import (
    CategorySummary,
    CriterionResult,
    EvaluationStatus,
    EvaluationSummary,
)

SCORE_QUANTIZE = Decimal("0.0001")
DEFAULT_WEIGHT = Decimal("1")


def round_score(value: Decimal) -> Decimal:
    """Round a normalized score to four decimal places for ``Numeric(5, 4)``."""
    return value.quantize(SCORE_QUANTIZE, rounding=ROUND_HALF_UP)


def _normalize_weights(
    metric_names: set[str],
    weights: Mapping[str, Decimal | int | float] | None,
) -> dict[str, Decimal]:
    if weights is None:
        return {name: DEFAULT_WEIGHT for name in metric_names}

    unknown = sorted(set(weights.keys()) - metric_names)
    if unknown:
        raise ValueError(f"Weights specified for unknown metric(s): {', '.join(unknown)}.")

    resolved: dict[str, Decimal] = {}
    for name in metric_names:
        raw = weights.get(name, DEFAULT_WEIGHT)
        if isinstance(raw, bool):
            raise ValueError(f"Weight for metric '{name}' must not be a boolean.")
        if isinstance(raw, Decimal):
            dec = raw
        elif isinstance(raw, (int, float)):
            dec = Decimal(str(raw))
        else:
            raise ValueError(f"Weight for metric '{name}' must be a numeric value.")
        if not dec.is_finite():
            raise ValueError(f"Weight for metric '{name}' must be finite.")
        if dec < Decimal("0"):
            raise ValueError(f"Weight for metric '{name}' must be non-negative.")
        resolved[name] = dec
    return resolved


def _is_scorable(result: CriterionResult, *, include_warnings: bool) -> bool:
    if result.status in (EvaluationStatus.SKIPPED, EvaluationStatus.ERROR):
        return False
    if result.status is EvaluationStatus.WARNING and not include_warnings:
        return False
    return result.score is not None


def _weighted_mean(
    items: Sequence[CriterionResult],
    weight_map: Mapping[str, Decimal],
    *,
    include_warnings: bool,
) -> Decimal | None:
    weighted_sum = Decimal("0")
    total_weight = Decimal("0")
    for item in items:
        if not _is_scorable(item, include_warnings=include_warnings):
            continue
        assert item.score is not None
        weight = weight_map[item.metric_name]
        if weight == Decimal("0"):
            continue
        weighted_sum += item.score * weight
        total_weight += weight

    if total_weight == Decimal("0"):
        return None
    return round_score(weighted_sum / total_weight)


def aggregate_results(
    results: Sequence[CriterionResult],
    *,
    weights: Mapping[str, Decimal | int | float] | None = None,
    include_warnings: bool = True,
) -> EvaluationSummary:
    """Aggregate criterion results into category and overall summaries.

    - ``skipped`` and ``error`` outcomes are always excluded from denominators.
    - ``warning`` outcomes with a numeric score are included by default and
      can be excluded by setting ``include_warnings=False``.
    - Returns ``overall_score=None`` when no eligible results have a positive
      combined weight.
    """
    metric_names: set[str] = set()
    for result in results:
        if not isinstance(result, CriterionResult):
            raise TypeError("All results must be CriterionResult instances.")
        if result.metric_name in metric_names:
            raise ValueError(f"Duplicate metric_name '{result.metric_name}' in results.")
        metric_names.add(result.metric_name)

    weight_map = _normalize_weights(metric_names, weights)

    counts: dict[str, int] = {status.value: 0 for status in EvaluationStatus}
    by_category: dict[str, list[CriterionResult]] = {}

    for result in results:
        counts[result.status.value] += 1
        by_category.setdefault(result.category.value, []).append(result)

    category_scores: dict[str, CategorySummary] = {}
    for category_key in sorted(by_category.keys()):
        cat_items = by_category[category_key]
        cat_counts: dict[str, int] = {status.value: 0 for status in EvaluationStatus}
        for item in cat_items:
            cat_counts[item.status.value] += 1
        category_scores[category_key] = CategorySummary(
            score=_weighted_mean(
                cat_items,
                weight_map,
                include_warnings=include_warnings,
            ),
            passed=cat_counts[EvaluationStatus.PASSED.value],
            failed=cat_counts[EvaluationStatus.FAILED.value],
            warning=cat_counts[EvaluationStatus.WARNING.value],
            skipped=cat_counts[EvaluationStatus.SKIPPED.value],
            error=cat_counts[EvaluationStatus.ERROR.value],
            total=len(cat_items),
        )

    return EvaluationSummary(
        overall_score=_weighted_mean(
            results,
            weight_map,
            include_warnings=include_warnings,
        ),
        passed=counts[EvaluationStatus.PASSED.value],
        failed=counts[EvaluationStatus.FAILED.value],
        warning=counts[EvaluationStatus.WARNING.value],
        skipped=counts[EvaluationStatus.SKIPPED.value],
        error=counts[EvaluationStatus.ERROR.value],
        total=len(results),
        include_warnings=include_warnings,
        category_scores=category_scores,
    )
