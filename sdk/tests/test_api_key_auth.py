"""Tests for SDK optional API-key authentication (sync & async)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import httpx
import pytest

from trustlayer import AsyncTrustLayer, SDKConfig, TrustLayer, TrustLayerValidationError

PROJECT_ID = str(uuid.uuid4())
AGENT_ID = str(uuid.uuid4())
FAKE_API_KEY = "tl_test_010203040506_fakeSecretKeyValue0123456789abcdef"


def _receipt_body() -> dict:
    return {
        "id": str(uuid.uuid4()),
        "project_id": PROJECT_ID,
        "agent_id": AGENT_ID,
        "external_trace_id": "auth-test",
        "status": "completed",
        "span_count": 1,
        "llm_call_count": 0,
        "tool_call_count": 0,
        "span_id_map": {"root": str(uuid.uuid4())},
        "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }


def test_sdk_config_api_key_validation_and_repr_redaction() -> None:
    cfg = SDKConfig(
        api_url="http://localhost:8000",
        project_id=PROJECT_ID,
        agent_id=AGENT_ID,
        api_key=FAKE_API_KEY,
    )
    assert cfg.api_key == FAKE_API_KEY
    assert FAKE_API_KEY not in repr(cfg)

    for bad in ("", "has space", "line\nbreak", 123):
        with pytest.raises(TrustLayerValidationError) as exc_info:
            SDKConfig(
                api_url="http://localhost:8000",
                project_id=PROJECT_ID,
                agent_id=AGENT_ID,
                api_key=bad,  # type: ignore[arg-type]
            )
        if isinstance(bad, str) and bad:
            assert bad not in str(exc_info.value)


def test_sync_client_sends_api_key_header_only_when_configured() -> None:
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(201, content=json.dumps(_receipt_body()))

    transport = httpx.MockTransport(handler)
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=PROJECT_ID,
        agent_id=AGENT_ID,
        api_key=FAKE_API_KEY,
        transport=transport,
    ) as client:
        with client.trace(external_trace_id="auth-test") as trace:
            with trace.span("root"):
                pass

    assert len(captured) == 1
    assert captured[0].headers["X-API-Key"] == FAKE_API_KEY
    assert FAKE_API_KEY not in str(captured[0].url)

    # Without api_key, header is omitted.
    captured.clear()
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=PROJECT_ID,
        agent_id=AGENT_ID,
        transport=httpx.MockTransport(handler),
    ) as no_key_client:
        with no_key_client.trace(external_trace_id="auth-test") as trace:
            with trace.span("root"):
                pass
    assert "x-api-key" not in {k.lower() for k in captured[0].headers}


def test_async_client_sends_api_key_header_and_never_leaks_on_401() -> None:
    import asyncio

    captured: list[httpx.Request] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(201, content=json.dumps(_receipt_body()))

    async def run() -> None:
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=PROJECT_ID,
            agent_id=AGENT_ID,
            api_key=FAKE_API_KEY,
            transport=httpx.MockTransport(ok_handler),
        ) as client:
            async with client.trace(external_trace_id="auth-test") as trace:
                async with trace.span("root"):
                    pass

        assert captured[0].headers["X-API-Key"] == FAKE_API_KEY
        assert FAKE_API_KEY not in str(captured[0].url)

        def unauth_handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                401,
                json={"detail": "Invalid API key.", "code": "unauthorized"},
            )

        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=PROJECT_ID,
            agent_id=AGENT_ID,
            api_key=FAKE_API_KEY,
            on_error="raise",
            transport=httpx.MockTransport(unauth_handler),
        ) as failing_client:
            with pytest.raises(Exception) as exc_info:
                async with failing_client.trace(external_trace_id="auth-test") as trace:
                    async with trace.span("root"):
                        pass
            assert FAKE_API_KEY not in str(exc_info.value)

    asyncio.run(run())
