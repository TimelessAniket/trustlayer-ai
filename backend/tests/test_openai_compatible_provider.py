"""MockTransport tests for Phase 4.7C OpenAI-compatible LLM judge provider."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.evaluation import (
    CriterionConfig,
    EvaluationCategory,
    EvaluationStatus,
    LLMJudgeEvaluator,
    TraceEvidence,
    build_default_registry,
    register_llm_judge_evaluator,
)
from app.evaluation.evidence import freeze_optional_mapping
from app.evaluation.judge import (
    JudgeCredentialsMissingError,
    JudgeProvider,
    JudgeRateLimitError,
    JudgeResponseError,
    JudgeTimeoutError,
    JudgeUnavailableError,
    build_judge_request,
)
from app.evaluation.judge.providers import (
    JudgePricing,
    OpenAICompatibleJudgeProvider,
    create_judge_provider_from_settings,
    validate_judge_base_url,
)

SYNTH_KEY = "sk-SYNTHETIC_ADAPTER_KEY_0123456789abcdef"
REMOTE_URL = "https://judge.example.com/v1"


def _sample_request():
    return build_judge_request(
        rubric="Check whether the reply answers the customer politely.",
        evidence_payload={"trace.output_data": {"answer": "Your order is on the way."}},
    )


def _success_envelope(
    *,
    content: str | None = None,
    usage: dict[str, Any] | None = None,
    include_usage: bool = True,
) -> dict[str, Any]:
    verdict_json = content or json.dumps(
        {
            "score": 0.9,
            "confidence": 0.85,
            "explanation": "Polite and direct response.",
            "evidence_references": ["trace.output_data"],
            "limitations": ["Single-turn sample."],
        }
    )
    payload: dict[str, Any] = {
        "id": "chatcmpl-mock-1",
        "model": "mock-gpt-judge",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": verdict_json}}],
    }
    if include_usage:
        payload["usage"] = (
            {"prompt_tokens": 200, "completion_tokens": 50, "total_tokens": 250}
            if usage is None
            else usage
        )
    return payload


def _make_evidence(output_data: dict[str, Any] | None) -> TraceEvidence:
    now = datetime.now(UTC)
    return TraceEvidence(
        trace_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        agent_id=uuid.uuid4(),
        agent_name="a",
        agent_framework="langgraph",
        external_trace_id="ext",
        status="completed",
        input_data=None,
        output_data=freeze_optional_mapping(output_data),
        error_message=None,
        start_time=now,
        end_time=now + timedelta(milliseconds=10),
        total_latency_ms=10,
        created_at=now,
        spans=(),
        llm_calls=(),
        tool_calls=(),
    )


def test_successful_structured_response_usage_and_cost() -> None:
    captured: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        captured.append(req)
        return httpx.Response(200, json=_success_envelope())

    pricing = JudgePricing(
        input_cost_per_million=Decimal("1.00"),
        output_cost_per_million=Decimal("2.00"),
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleJudgeProvider(
            base_url=REMOTE_URL,
            api_key=SecretStr(SYNTH_KEY),
            model_name="configured-model",
            pricing=pricing,
            client=client,
        )
        assert isinstance(provider, JudgeProvider)
        assert SYNTH_KEY not in repr(provider)

        resp = provider.evaluate(_sample_request())

    assert len(captured) == 1
    sent = captured[0]
    assert str(sent.url) == "https://judge.example.com/v1/chat/completions"
    assert sent.headers["authorization"] == f"Bearer {SYNTH_KEY}"
    sent_json = json.loads(sent.content.decode("utf-8"))
    assert sent_json["response_format"] == {"type": "json_object"}
    assert "tools" not in sent_json
    assert "<untrusted_trace_evidence>" in sent_json["messages"][1]["content"]

    assert resp.provider == "openai_compatible"
    assert resp.model == "mock-gpt-judge"
    assert resp.provider_request_id == "chatcmpl-mock-1"
    assert resp.latency_ms >= 0
    assert resp.usage.input_tokens == 200
    assert resp.usage.output_tokens == 50
    assert resp.usage.total_tokens == 250
    # 200/1e6 * 1.00 + 50/1e6 * 2.00 = 0.000300
    assert resp.usage.estimated_cost == Decimal("0.000300")


def test_missing_usage_and_cost_remain_none() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_success_envelope(include_usage=False))

    pricing = JudgePricing(
        input_cost_per_million=Decimal("1.00"),
        output_cost_per_million=Decimal("2.00"),
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAICompatibleJudgeProvider(
            base_url=REMOTE_URL,
            api_key=SYNTH_KEY,
            model_name="m",
            pricing=pricing,
            client=client,
        )
        resp = provider.evaluate(_sample_request())

    assert resp.usage.usage_reported is False
    assert resp.usage.input_tokens is None
    assert resp.usage.output_tokens is None
    assert resp.usage.total_tokens is None
    assert resp.usage.estimated_cost is None


def test_error_mapping_no_retries_and_no_secret_leaks() -> None:
    cases = [
        (401, JudgeCredentialsMissingError),
        (403, JudgeCredentialsMissingError),
        (429, JudgeRateLimitError),
        (500, JudgeUnavailableError),
        (503, JudgeUnavailableError),
        (302, JudgeResponseError),
        (400, JudgeResponseError),
    ]
    for status_code, exc_cls in cases:
        attempts = 0

        def handler(_req: httpx.Request, code: int = status_code) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            headers = {"location": "https://evil.example.com/steal"} if code == 302 else {}
            return httpx.Response(
                code,
                headers=headers,
                text=f"raw body containing {SYNTH_KEY}",
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleJudgeProvider(
                base_url=REMOTE_URL,
                api_key=SYNTH_KEY,
                model_name="m",
                client=client,
            )
            with pytest.raises(exc_cls) as exc_info:
                provider.evaluate(_sample_request())

        # Exactly one attempt (never auto-retries billable POST requests)
        assert attempts == 1
        assert SYNTH_KEY not in str(exc_info.value)

    # Timeout
    def timeout_handler(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with httpx.Client(transport=httpx.MockTransport(timeout_handler)) as client:
        p = OpenAICompatibleJudgeProvider(
            base_url=REMOTE_URL,
            api_key=SYNTH_KEY,
            model_name="m",
            client=client,
        )
        with pytest.raises(JudgeTimeoutError):
            p.evaluate(_sample_request())

    # Connection error
    def conn_handler(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with httpx.Client(transport=httpx.MockTransport(conn_handler)) as client:
        p = OpenAICompatibleJudgeProvider(
            base_url=REMOTE_URL,
            api_key=SYNTH_KEY,
            model_name="m",
            client=client,
        )
        with pytest.raises(JudgeUnavailableError):
            p.evaluate(_sample_request())


def test_malformed_envelopes_and_oversized_responses() -> None:
    bad_responses = [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=["not", "an", "object"]),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {}}]}),
        httpx.Response(200, headers={"content-length": "999999"}, json=_success_envelope()),
        httpx.Response(200, text="x" * 1024),
    ]
    for resp in bad_responses:
        def handler(_req: httpx.Request, r: httpx.Response = resp) -> httpx.Response:
            return r

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            provider = OpenAICompatibleJudgeProvider(
                base_url=REMOTE_URL,
                api_key=SYNTH_KEY,
                model_name="m",
                max_response_bytes=512,
                client=client,
            )
            with pytest.raises(JudgeResponseError):
                provider.evaluate(_sample_request())


@pytest.mark.parametrize(
    "unsafe_url",
    [
        "http://api.example.com/v1",
        "http://localhost:8001/v1",
        "https://localhost:8001/v1",
        "https://127.0.0.1/v1",
        "https://10.0.0.1/v1",
        "https://192.168.1.10/v1",
        "https://169.254.169.254/latest/meta-data",
        "https://metadata.google.internal/v1",
        "https://service.internal/v1",
        "https://user:pass@judge.example.com/v1",
        "https://judge.example.com/v1?api_key=x",
        "file:///etc/passwd",
        "   ",
    ],
)
def test_validate_judge_base_url_blocks_unsafe_endpoints(unsafe_url: str) -> None:
    with pytest.raises(ValueError):
        validate_judge_base_url(unsafe_url, allow_localhost_http=False)


def test_localhost_http_allowed_only_when_explicitly_enabled() -> None:
    assert (
        validate_judge_base_url("http://localhost:11434/v1/", allow_localhost_http=True)
        == "http://localhost:11434/v1"
    )
    assert (
        validate_judge_base_url("http://127.0.0.1:8080/v1", allow_localhost_http=True)
        == "http://127.0.0.1:8080/v1"
    )
    # Remote HTTP still blocked even when allow_localhost_http=True!
    with pytest.raises(ValueError):
        validate_judge_base_url("http://api.example.com/v1", allow_localhost_http=True)


def test_factory_respects_kill_switch_credentials_and_consent_gate() -> None:
    # Default disabled -> None
    s_default = Settings(
        _env_file=None,
        llm_judge_enabled=False,
        llm_provider="openai_compatible",
        llm_base_url=REMOTE_URL,
        llm_api_key=SecretStr(SYNTH_KEY),
        llm_model="m",
    )
    assert create_judge_provider_from_settings(s_default) is None

    # Missing API key -> None
    s_nokey = Settings(
        _env_file=None,
        llm_judge_enabled=True,
        llm_provider="openai_compatible",
        llm_base_url=REMOTE_URL,
        llm_api_key=SecretStr(""),
        llm_model="m",
    )
    assert create_judge_provider_from_settings(s_nokey) is None

    # Unsupported provider -> ValueError
    s_badprov = Settings(
        _env_file=None,
        llm_judge_enabled=True,
        llm_provider="anthropic",
        llm_base_url=REMOTE_URL,
        llm_api_key=SecretStr(SYNTH_KEY),
        llm_model="m",
    )
    with pytest.raises(ValueError, match="Unsupported llm_provider"):
        create_judge_provider_from_settings(s_badprov)

    # Full end-to-end with LLMJudgeEvaluator + MockTransport + consent gate
    calls = 0

    def handler(_req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_success_envelope())

    s_ok = Settings(
        _env_file=None,
        llm_judge_enabled=True,
        llm_provider="openai_compatible",
        llm_base_url=REMOTE_URL,
        llm_api_key=SecretStr(SYNTH_KEY),
        llm_model="mock-gpt-judge",
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        provider = create_judge_provider_from_settings(s_ok, client=client)
        assert provider is not None
        assert "llm_judge" not in build_default_registry()

        registry = build_default_registry()
        register_llm_judge_evaluator(
            registry,
            provider,
            server_enabled=True,
            credentials_configured=True,
        )
        judge = registry.get("llm_judge")
        assert isinstance(judge, LLMJudgeEvaluator)

        ev = _make_evidence({"answer": "Order shipped."})
        # Consent disabled -> 0 HTTP requests
        r_skip = judge.evaluate(
            ev,
            CriterionConfig(
                type="llm_judge",
                metric_name="q",
                category=EvaluationCategory.RESPONSE_CORRECTNESS,
                params={"rubric": "Check clarity.", "include_outputs": True},
            ),
        )
        assert r_skip.status is EvaluationStatus.SKIPPED
        assert calls == 0

        # Consent enabled -> 1 HTTP request -> PASSED
        r_pass = judge.evaluate(
            ev,
            CriterionConfig(
                type="llm_judge",
                metric_name="q",
                category=EvaluationCategory.RESPONSE_CORRECTNESS,
                params={
                    "rubric": "Check clarity.",
                    "allow_external_llm": True,
                    "include_outputs": True,
                },
            ),
        )
        assert r_pass.status is EvaluationStatus.PASSED
        assert r_pass.score == Decimal("0.9000")
        assert calls == 1
