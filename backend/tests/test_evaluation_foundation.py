"""Unit tests for the Phase 4.2 evaluation foundation package."""

from __future__ import annotations

import json
import uuid
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from app.evaluation import (
    BaseEvaluator,
    CriterionConfig,
    CriterionResult,
    EvaluationCategory,
    EvaluationDefinitionCreate,
    EvaluationDefinitionSnapshot,
    EvaluationStatus,
    EvaluatorAlreadyRegisteredError,
    EvaluatorRegistry,
    RequiredEvidence,
    UnknownEvaluatorError,
    aggregate_results,
    round_score,
)


class _DummyEvaluator(BaseEvaluator):
    evaluator_type = "dummy_check"
    version = "1.0.0"
    category = EvaluationCategory.EXECUTION_QUALITY
    required_evidence = RequiredEvidence(spans=True)

    def evaluate(self, evidence: Any, config: CriterionConfig) -> CriterionResult:
        _ = evidence
        return CriterionResult(
            metric_name=config.metric_name,
            category=self.category,
            status=EvaluationStatus.PASSED,
            score=Decimal("1.0000"),
            passed=True,
        )


def test_criterion_result_valid_statuses_and_boundaries() -> None:
    passed = CriterionResult(
        metric_name="m_pass",
        category=EvaluationCategory.TASK_COMPLETION,
        status=EvaluationStatus.PASSED,
        score=Decimal("1.0000"),
        passed=True,
        confidence=Decimal("0.9500"),
        explanation="All required keys present.",
        metadata={"matched": ["answer"]},
    )
    failed = CriterionResult(
        metric_name="m_fail",
        category=EvaluationCategory.TOOL_ACCURACY,
        status=EvaluationStatus.FAILED,
        score=Decimal("0"),
        passed=False,
        confidence=Decimal("1"),
    )
    warn_scored = CriterionResult(
        metric_name="m_warn_scored",
        category=EvaluationCategory.SECURITY,
        status=EvaluationStatus.WARNING,
        score=Decimal("0.6000"),
        passed=None,
    )
    warn_unscored = CriterionResult(
        metric_name="m_warn_unscored",
        category=EvaluationCategory.SECURITY,
        status=EvaluationStatus.WARNING,
        score=None,
        passed=None,
    )
    skipped = CriterionResult(
        metric_name="m_skip",
        category=EvaluationCategory.RESPONSE_CORRECTNESS,
        status=EvaluationStatus.SKIPPED,
        score=None,
        passed=None,
        explanation="output_data not captured",
    )
    error = CriterionResult(
        metric_name="m_err",
        category=EvaluationCategory.EXECUTION_QUALITY,
        status=EvaluationStatus.ERROR,
        score=None,
        passed=None,
        explanation="evaluator timeout",
    )

    assert passed.passed is True
    assert failed.score == Decimal("0")
    assert warn_scored.passed is None
    assert warn_unscored.score is None
    assert skipped.score is None
    assert error.score is None


@pytest.mark.parametrize(
    "kwargs",
    [
        # passed without score or with passed=False
        {
            "metric_name": "m",
            "category": EvaluationCategory.TASK_COMPLETION,
            "status": EvaluationStatus.PASSED,
            "score": None,
            "passed": True,
        },
        {
            "metric_name": "m",
            "category": EvaluationCategory.TASK_COMPLETION,
            "status": EvaluationStatus.PASSED,
            "score": Decimal("1"),
            "passed": False,
        },
        # failed without score or with passed=True
        {
            "metric_name": "m",
            "category": EvaluationCategory.TASK_COMPLETION,
            "status": EvaluationStatus.FAILED,
            "score": None,
            "passed": False,
        },
        {
            "metric_name": "m",
            "category": EvaluationCategory.TASK_COMPLETION,
            "status": EvaluationStatus.FAILED,
            "score": Decimal("0"),
            "passed": True,
        },
        # warning cannot set passed
        {
            "metric_name": "m",
            "category": EvaluationCategory.SECURITY,
            "status": EvaluationStatus.WARNING,
            "score": Decimal("0.5"),
            "passed": True,
        },
        # skipped/error cannot carry score or passed
        {
            "metric_name": "m",
            "category": EvaluationCategory.SECURITY,
            "status": EvaluationStatus.SKIPPED,
            "score": Decimal("0"),
            "passed": None,
        },
        {
            "metric_name": "m",
            "category": EvaluationCategory.SECURITY,
            "status": EvaluationStatus.SKIPPED,
            "score": None,
            "passed": False,
        },
        {
            "metric_name": "m",
            "category": EvaluationCategory.SECURITY,
            "status": EvaluationStatus.ERROR,
            "score": Decimal("0.1"),
            "passed": None,
        },
        # out of range / bool score or confidence
        {
            "metric_name": "m",
            "category": EvaluationCategory.SECURITY,
            "status": EvaluationStatus.PASSED,
            "score": Decimal("1.0001"),
            "passed": True,
        },
        {
            "metric_name": "m",
            "category": EvaluationCategory.SECURITY,
            "status": EvaluationStatus.FAILED,
            "score": Decimal("-0.01"),
            "passed": False,
        },
        {
            "metric_name": "m",
            "category": EvaluationCategory.SECURITY,
            "status": EvaluationStatus.PASSED,
            "score": True,
            "passed": True,
        },
        {
            "metric_name": "m",
            "category": EvaluationCategory.SECURITY,
            "status": EvaluationStatus.PASSED,
            "score": Decimal("1"),
            "passed": True,
            "confidence": Decimal("1.5"),
        },
        # unsupported category
        {
            "metric_name": "m",
            "category": "bias_fairness",
            "status": EvaluationStatus.PASSED,
            "score": Decimal("1"),
            "passed": True,
        },
        # blank metric_name
        {
            "metric_name": "   ",
            "category": EvaluationCategory.SECURITY,
            "status": EvaluationStatus.SKIPPED,
        },
    ],
)
def test_criterion_result_rejects_invalid_combinations(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CriterionResult(**kwargs)


def test_evaluator_registry_lifecycle() -> None:
    registry = EvaluatorRegistry()
    dummy = _DummyEvaluator()

    registry.register(dummy)
    assert "dummy_check" in registry
    assert registry.get("dummy_check") is dummy
    assert registry.list_types() == ["dummy_check"]

    with pytest.raises(EvaluatorAlreadyRegisteredError):
        registry.register(_DummyEvaluator())

    with pytest.raises(UnknownEvaluatorError):
        registry.get("nonexistent.module:eval")

    with pytest.raises(UnknownEvaluatorError):
        registry.get("   ")

    with pytest.raises(TypeError):
        registry.register(object())  # type: ignore[arg-type]

    class _BadTypeEvaluator(_DummyEvaluator):
        evaluator_type = "   "

    with pytest.raises(ValueError):
        registry.register(_BadTypeEvaluator())


def test_definitions_validation_and_snapshot_serialization() -> None:
    project_id = uuid.uuid4()
    agent_id = uuid.uuid4()
    c1 = CriterionConfig(
        type="max_latency",
        metric_name="latency_budget",
        category=EvaluationCategory.EXECUTION_QUALITY,
        params={"max_ms": 5000},
        weight=Decimal("2.0"),
    )
    c2 = CriterionConfig(
        type="required_tools",
        metric_name="tool_check",
        category=EvaluationCategory.TOOL_ACCURACY,
    )

    defn = EvaluationDefinitionCreate(
        project_id=project_id,
        agent_id=agent_id,
        name="  Support Eval  ",
        version="1.0.0",
        description="   ",
        criteria=[c1, c2],
    )
    assert defn.name == "Support Eval"
    assert defn.description is None

    snapshot = EvaluationDefinitionSnapshot(
        definition_id=uuid.uuid4(),
        project_id=project_id,
        agent_id=agent_id,
        name=defn.name,
        version=defn.version,
        criteria=tuple(defn.criteria),
    )
    serialized = snapshot.to_json_dict()
    assert json.loads(json.dumps(serialized)) == serialized
    assert serialized["version"] == "1.0.0"
    assert len(serialized["criteria"]) == 2

    # Reject empty name/version, bad version, duplicate metric names, negative weight, bad params
    with pytest.raises(ValidationError):
        EvaluationDefinitionCreate(
            project_id=project_id,
            name="   ",
            version="1.0.0",
            criteria=[c1],
        )
    with pytest.raises(ValidationError):
        EvaluationDefinitionCreate(
            project_id=project_id,
            name="Valid",
            version="bad version!",
            criteria=[c1],
        )
    with pytest.raises(ValidationError):
        EvaluationDefinitionCreate(
            project_id=project_id,
            name="Valid",
            version="1.0.0",
            criteria=[c1, c1],
        )
    with pytest.raises(ValidationError):
        CriterionConfig(
            type="max_latency",
            metric_name="lat",
            category=EvaluationCategory.EXECUTION_QUALITY,
            weight=Decimal("-1"),
        )
    with pytest.raises(ValidationError):
        CriterionConfig(
            type="max_latency",
            metric_name="lat",
            category=EvaluationCategory.EXECUTION_QUALITY,
            params={"bad": object()},
        )
    with pytest.raises(ValidationError):
        CriterionConfig(
            type="max_latency",
            metric_name="lat",
            category="unsupported_cat",  # type: ignore[arg-type]
        )


def test_scoring_equal_custom_warnings_skipped_error_and_rounding() -> None:
    # Empty
    empty = aggregate_results([])
    assert empty.overall_score is None
    assert empty.total == 0

    # All skipped / all error -> None (never 0)
    all_skipped = aggregate_results(
        [
            CriterionResult(
                metric_name="s1",
                category=EvaluationCategory.TASK_COMPLETION,
                status=EvaluationStatus.SKIPPED,
            ),
            CriterionResult(
                metric_name="e1",
                category=EvaluationCategory.SECURITY,
                status=EvaluationStatus.ERROR,
            ),
        ]
    )
    assert all_skipped.overall_score is None
    assert all_skipped.skipped == 1
    assert all_skipped.error == 1
    assert all_skipped.category_scores["task_completion"].score is None
    assert all_skipped.category_scores["security"].score is None

    # Mixed outcomes
    results = [
        CriterionResult(
            metric_name="task",
            category=EvaluationCategory.TASK_COMPLETION,
            status=EvaluationStatus.PASSED,
            score=Decimal("1.0"),
            passed=True,
        ),
        CriterionResult(
            metric_name="tools",
            category=EvaluationCategory.TOOL_ACCURACY,
            status=EvaluationStatus.FAILED,
            score=Decimal("0.0"),
            passed=False,
        ),
        CriterionResult(
            metric_name="warn",
            category=EvaluationCategory.SECURITY,
            status=EvaluationStatus.WARNING,
            score=Decimal("0.5"),
        ),
        CriterionResult(
            metric_name="skip",
            category=EvaluationCategory.RESPONSE_CORRECTNESS,
            status=EvaluationStatus.SKIPPED,
        ),
        CriterionResult(
            metric_name="err",
            category=EvaluationCategory.EXECUTION_QUALITY,
            status=EvaluationStatus.ERROR,
        ),
    ]

    # Equal weights, warnings included: (1.0 + 0.0 + 0.5) / 3 = 0.5000
    eq_incl = aggregate_results(results, include_warnings=True)
    assert eq_incl.overall_score == Decimal("0.5000")
    assert (eq_incl.passed, eq_incl.failed, eq_incl.warning, eq_incl.skipped, eq_incl.error) == (
        1,
        1,
        1,
        1,
        1,
    )

    # Equal weights, warnings excluded: (1.0 + 0.0) / 2 = 0.5000
    # Verify category score for security becomes None when warnings excluded
    eq_excl = aggregate_results(results, include_warnings=False)
    assert eq_excl.overall_score == Decimal("0.5000")
    assert eq_excl.category_scores["security"].score is None

    # Custom weights: (1.0*3 + 0.0*1 + 0.5*2) / 6 = 4 / 6 = 0.6667
    weighted = aggregate_results(
        results,
        weights={"task": Decimal("3"), "tools": Decimal("1"), "warn": Decimal("2")},
        include_warnings=True,
    )
    assert weighted.overall_score == Decimal("0.6667")
    assert round_score(Decimal("0.12345")) == Decimal("0.1235")

    # Zero total eligible weight -> None
    zero_w = aggregate_results(
        results[:1],
        weights={"task": Decimal("0")},
    )
    assert zero_w.overall_score is None

    # Invalid weights rejected
    with pytest.raises(ValueError, match="non-negative"):
        aggregate_results(results[:1], weights={"task": Decimal("-1")})
    with pytest.raises(ValueError, match="unknown metric"):
        aggregate_results(results[:1], weights={"nope": Decimal("1")})
