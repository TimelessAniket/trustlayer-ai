"""Optional, consent-gated LLM-as-judge evaluator using injected ``JudgeProvider``.

Security & honesty guarantees:
- Requires BOTH server-level enablement (``server_enabled=True``) AND explicit
  per-criterion consent (``allow_external_llm=True``, default ``False``).
- Never constructs a provider implicitly and never falls back to an LLM.
- Returns ``SKIPPED`` when consent is absent, server is disabled, credentials
  are missing, or no permitted evidence is available.
- Returns ``ERROR`` (never ``PASSED``) for provider errors or malformed verdicts.
- Never persists raw prompts, raw evidence payloads, or raw model output.
- Always records ``verdict_is_probabilistic=True`` and derives ``passed``
  deterministically from ``score >= pass_threshold``.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.evaluation.base import BaseEvaluator
from app.evaluation.definitions import CriterionConfig
from app.evaluation.evidence import TraceEvidence
from app.evaluation.judge.contract import JudgeProvider, JudgeProviderError
from app.evaluation.judge.parser import JudgeParseError, parse_judge_verdict
from app.evaluation.judge.prompt_builder import (
    DEFAULT_JUDGE_OUTPUT_TOKENS,
    DEFAULT_JUDGE_TEMPERATURE,
    DEFAULT_JUDGE_TIMEOUT_SECONDS,
    MAX_JUDGE_OUTPUT_TOKENS,
    MAX_RUBRIC_LENGTH,
    PROMPT_VERSION,
    build_judge_request,
)
from app.evaluation.judge.redaction import (
    MAX_FIELD_CHARS,
    MAX_TOTAL_PAYLOAD_CHARS,
    EvidenceSelection,
    select_and_redact_evidence,
)
from app.evaluation.types import (
    CriterionResult,
    EvaluationCategory,
    EvaluationStatus,
    RequiredEvidence,
)

_QUANTIZE_4 = Decimal("0.0001")


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(_QUANTIZE_4, rounding=ROUND_HALF_UP)


def _parse_threshold(value: object) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("pass_threshold must be numeric between 0 and 1, not a boolean.")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, float, str)):
        try:
            dec = Decimal(str(value))
        except Exception as exc:
            raise ValueError("pass_threshold must be a valid decimal.") from exc
    else:
        raise ValueError("pass_threshold must be numeric between 0 and 1.")
    if not dec.is_finite() or dec < Decimal("0") or dec > Decimal("1"):
        raise ValueError("pass_threshold must be between 0 and 1 inclusive.")
    return dec


class LLMJudgeParams(BaseModel):
    """Strict, consent-gated parameter model for ``LLMJudgeEvaluator``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rubric: str = Field(..., min_length=1, max_length=MAX_RUBRIC_LENGTH)
    pass_threshold: Decimal = Field(default=Decimal("0.7"))
    allow_external_llm: bool = False
    include_inputs: bool = False
    include_outputs: bool = False
    include_tool_arguments: bool = False
    include_tool_results: bool = False
    include_span_metadata: bool = False
    redact_pii: bool = False
    timeout_seconds: float = Field(default=DEFAULT_JUDGE_TIMEOUT_SECONDS, gt=0, le=120.0)
    temperature: float = Field(default=DEFAULT_JUDGE_TEMPERATURE, ge=0.0, le=2.0)
    max_output_tokens: int = Field(
        default=DEFAULT_JUDGE_OUTPUT_TOKENS,
        ge=64,
        le=MAX_JUDGE_OUTPUT_TOKENS,
    )
    max_field_chars: int = Field(default=MAX_FIELD_CHARS, ge=128, le=MAX_FIELD_CHARS)
    max_total_chars: int = Field(
        default=MAX_TOTAL_PAYLOAD_CHARS,
        ge=256,
        le=MAX_TOTAL_PAYLOAD_CHARS,
    )

    @field_validator("rubric")
    @classmethod
    def check_rubric(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("rubric must not be empty or whitespace.")
        return cleaned

    @field_validator("pass_threshold", mode="before")
    @classmethod
    def check_threshold(cls, value: object) -> Decimal:
        return _parse_threshold(value)


class LLMJudgeEvaluator(BaseEvaluator):
    """Provider-independent LLM-as-judge evaluator requiring explicit consent."""

    evaluator_type = "llm_judge"
    version = "1.0.0"
    category = EvaluationCategory.RESPONSE_CORRECTNESS
    allows_any_category = True
    required_evidence = RequiredEvidence()

    def __init__(
        self,
        provider: JudgeProvider | None = None,
        *,
        server_enabled: bool = False,
        credentials_configured: bool = False,
    ) -> None:
        self._provider = provider
        self._server_enabled = bool(server_enabled)
        self._credentials_configured = bool(credentials_configured)

    def validate_params(self, params: dict[str, Any]) -> LLMJudgeParams:
        try:
            return LLMJudgeParams.model_validate(params)
        except ValidationError as exc:
            raise ValueError(f"Invalid parameters for '{self.evaluator_type}'.") from exc

    def _skipped(
        self,
        config: CriterionConfig,
        *,
        reason: str,
        explanation: str,
        extra: dict[str, Any] | None = None,
    ) -> CriterionResult:
        meta: dict[str, Any] = {
            "reason": reason,
            "verdict_is_probabilistic": True,
            "prompt_version": PROMPT_VERSION,
        }
        if extra:
            meta.update(extra)
        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.SKIPPED,
            explanation=explanation,
            metadata=meta,
        )

    def _error(
        self,
        config: CriterionConfig,
        *,
        reason: str,
        explanation: str,
        extra: dict[str, Any] | None = None,
    ) -> CriterionResult:
        meta: dict[str, Any] = {
            "reason": reason,
            "verdict_is_probabilistic": True,
            "prompt_version": PROMPT_VERSION,
        }
        if extra:
            meta.update(extra)
        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.ERROR,
            explanation=explanation,
            metadata=meta,
        )

    def evaluate(self, evidence: TraceEvidence, config: CriterionConfig) -> CriterionResult:
        params = self.validate_params(config.params)

        # Gate 1: Explicit per-criterion data-egress consent (default False).
        if not params.allow_external_llm:
            return self._skipped(
                config,
                reason="external_llm_consent_disabled",
                explanation=(
                    "External LLM evaluation consent is disabled for this criterion; "
                    "no trace data was transmitted."
                ),
            )

        # Gate 2: Server-level operational kill-switch.
        if not self._server_enabled:
            return self._skipped(
                config,
                reason="llm_judge_disabled_by_server",
                explanation=(
                    "LLM judge evaluation is disabled by server configuration; "
                    "no trace data was transmitted."
                ),
            )

        # Gate 3: Injected provider and configured credentials.
        if self._provider is None or not self._credentials_configured:
            return self._skipped(
                config,
                reason="judge_credentials_missing",
                explanation=(
                    "Judge provider or credentials are not configured; "
                    "no trace data was transmitted."
                ),
            )

        # Gate 4: Minimal evidence selection & redaction (all sources default False).
        selection = EvidenceSelection(
            include_inputs=params.include_inputs,
            include_outputs=params.include_outputs,
            include_tool_arguments=params.include_tool_arguments,
            include_tool_results=params.include_tool_results,
            include_span_metadata=params.include_span_metadata,
            redact_pii=params.redact_pii,
            max_field_chars=params.max_field_chars,
            max_total_chars=params.max_total_chars,
        )
        bundle = select_and_redact_evidence(evidence, selection)
        if not bundle.sources_included:
            return self._skipped(
                config,
                reason="evidence_unavailable",
                explanation=(
                    "No permitted trace evidence sources were captured or selected; "
                    "no trace data was transmitted."
                ),
                extra={
                    "sources_included": [],
                    "sources_unavailable": list(bundle.sources_unavailable),
                    "evidence_truncated": bundle.truncated,
                },
            )

        request = build_judge_request(
            rubric=params.rubric,
            evidence_payload=bundle.payload,
            timeout_seconds=params.timeout_seconds,
            temperature=params.temperature,
            max_output_tokens=params.max_output_tokens,
        )

        try:
            response = self._provider.evaluate(request)
        except JudgeProviderError as exc:
            return self._error(
                config,
                reason=exc.error_code,
                explanation=f"LLM judge provider failed ({exc.error_code}).",
                extra={
                    "judge_provider": getattr(self._provider, "provider_name", "unknown"),
                    "judge_model": getattr(self._provider, "model_name", "unknown"),
                    "evidence_truncated": bundle.truncated,
                    "sources_included": list(bundle.sources_included),
                    "sources_unavailable": list(bundle.sources_unavailable),
                },
            )

        usage_meta: dict[str, Any] = {
            "input_tokens": response.usage.input_tokens,
            "output_tokens": response.usage.output_tokens,
            "total_tokens": response.usage.total_tokens,
            "estimated_cost": (
                format(response.usage.estimated_cost, "f")
                if response.usage.estimated_cost is not None
                else None
            ),
            "usage_reported": response.usage.usage_reported,
        }
        common_meta: dict[str, Any] = {
            "verdict_is_probabilistic": True,
            "judge_provider": response.provider,
            "judge_model": response.model,
            "latency_ms": response.latency_ms,
            "provider_request_id": response.provider_request_id,
            "prompt_version": request.prompt_version,
            "temperature": request.temperature,
            "pass_threshold": str(params.pass_threshold),
            "evidence_truncated": bundle.truncated,
            "sources_included": list(bundle.sources_included),
            "sources_unavailable": list(bundle.sources_unavailable),
            "judge_usage": usage_meta,
        }

        try:
            verdict = parse_judge_verdict(
                response.raw_text,
                allowed_references=bundle.allowed_references,
            )
        except JudgeParseError:
            return self._error(
                config,
                reason="malformed_judge_output",
                explanation=(
                    "LLM judge returned invalid or non-conforming structured output; "
                    "raw response was discarded."
                ),
                extra=common_meta,
            )

        score = _quantize(verdict.score)
        passed = score >= params.pass_threshold
        confidence = _quantize(verdict.confidence) if verdict.confidence is not None else None

        common_meta["evidence_references"] = list(verdict.evidence_references)
        common_meta["limitations"] = list(verdict.limitations)

        return CriterionResult(
            metric_name=config.metric_name,
            category=config.category,
            status=EvaluationStatus.PASSED if passed else EvaluationStatus.FAILED,
            score=score,
            passed=passed,
            confidence=confidence,
            explanation=verdict.explanation,
            metadata=common_meta,
        )
