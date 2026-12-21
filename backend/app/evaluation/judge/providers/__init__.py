"""Explicit provider factory for optional LLM judge HTTP adapters.

Never constructs providers on module import and never performs network calls.
"""

from __future__ import annotations

import httpx

from app.core.config import Settings
from app.evaluation.judge.providers.openai_compatible import (
    JudgePricing,
    OpenAICompatibleJudgeProvider,
    validate_judge_base_url,
)


def create_judge_provider_from_settings(
    settings: Settings,
    *,
    pricing: JudgePricing | None = None,
    client: httpx.Client | None = None,
) -> OpenAICompatibleJudgeProvider | None:
    """Build an ``OpenAICompatibleJudgeProvider`` only when enabled and configured.

    Returns ``None`` when ``settings.llm_judge_enabled`` is ``False`` or when
    required credentials/model/base URL settings are blank.
    """
    if not settings.llm_judge_enabled:
        return None
    if not settings.llm_api_key.get_secret_value().strip():
        return None
    if not settings.llm_model.strip() or not settings.llm_base_url.strip():
        return None

    provider = settings.llm_provider.strip().lower()
    if provider != "openai_compatible":
        raise ValueError(
            f"Unsupported llm_provider '{settings.llm_provider}'. "
            "Supported value: 'openai_compatible'."
        )

    validate_judge_base_url(
        settings.llm_base_url,
        allow_localhost_http=settings.llm_allow_localhost_http,
    )
    return OpenAICompatibleJudgeProvider(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model_name=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
        allow_localhost_http=settings.llm_allow_localhost_http,
        pricing=pricing,
        client=client,
    )


__all__ = [
    "JudgePricing",
    "OpenAICompatibleJudgeProvider",
    "create_judge_provider_from_settings",
    "validate_judge_base_url",
]
