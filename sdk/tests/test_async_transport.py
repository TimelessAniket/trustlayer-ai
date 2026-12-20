import asyncio
import json
import uuid
from decimal import Decimal

import httpx
import pytest

from trustlayer import (
    AsyncHTTPTransport,
    SDKConfig,
    SpanType,
    TraceContext,
    TraceStatus,
    TrustLayerAPIError,
    TrustLayerConflictError,
    TrustLayerStateError,
    TrustLayerTransportError,
)


def _make_config() -> SDKConfig:
    return SDKConfig(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        timeout=5.0,
    )


def _make_payload(cfg: SDKConfig) -> tuple[dict, str]:
    with TraceContext(cfg, external_trace_id="async-transport-001") as trace:
        with trace.span("root", SpanType.LLM) as span:
            span.record_llm_call(
                provider="openai",
                model_name="gpt-4o-mini",
                input_tokens=15,
                output_tokens=10,
                estimated_cost=Decimal("0.000020"),
            )
            client_span_id = span.span_id
    return trace.to_payload(), client_span_id


def test_async_submit_success_and_receipt_parsing() -> None:
    async def run() -> None:
        cfg = _make_config()
        payload, client_span_id = _make_payload(cfg)
        persisted_trace_id = str(uuid.uuid4())
        persisted_span_id = str(uuid.uuid4())
        captured: dict = {}

        async def handler(request: httpx.Request) -> httpx.Response:
            captured["method"] = request.method
            captured["url"] = str(request.url)
            captured["json"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                201,
                json={
                    "id": persisted_trace_id,
                    "project_id": cfg.project_id,
                    "agent_id": cfg.agent_id,
                    "external_trace_id": "async-transport-001",
                    "status": "completed",
                    "span_count": 1,
                    "llm_call_count": 1,
                    "tool_call_count": 0,
                    "span_id_map": {client_span_id: persisted_span_id},
                    "created_at": "2026-12-20T10:00:02Z",
                },
            )

        async with AsyncHTTPTransport(cfg, transport=httpx.MockTransport(handler)) as transport:
            receipt = await transport.submit_trace(payload)

        assert captured["method"] == "POST"
        assert captured["url"] == "http://localhost:8000/api/v1/traces"
        assert captured["json"]["llm_calls"][0]["estimated_cost"] == "0.000020"
        assert receipt.id == persisted_trace_id
        assert receipt.status is TraceStatus.COMPLETED
        assert receipt.span_id_map == {client_span_id: persisted_span_id}

    asyncio.run(run())


def test_async_http_error_mapping() -> None:
    async def run() -> None:
        cfg = _make_config()
        payload, _ = _make_payload(cfg)

        def make_transport(status: int, body: object) -> AsyncHTTPTransport:
            async def handler(_request: httpx.Request) -> httpx.Response:
                return httpx.Response(status, json=body)

            return AsyncHTTPTransport(cfg, transport=httpx.MockTransport(handler))

        async with make_transport(404, {"detail": "Missing", "code": "not_found"}) as t:
            with pytest.raises(TrustLayerAPIError) as exc_404:
                await t.submit_trace(payload)
            assert exc_404.value.status_code == 404
            assert exc_404.value.code == "not_found"

        async with make_transport(409, {"detail": "Duplicate", "code": "conflict"}) as t:
            with pytest.raises(TrustLayerConflictError) as exc_409:
                await t.submit_trace(payload)
            assert exc_409.value.status_code == 409

        async with make_transport(
            422,
            {
                "detail": [
                    {
                        "loc": ["body", "spans", 0, "name"],
                        "msg": "Field required",
                        "input": "TOP_SECRET_VALUE",
                    }
                ]
            },
        ) as t:
            with pytest.raises(TrustLayerAPIError) as exc_422:
                await t.submit_trace(payload)
            assert exc_422.value.status_code == 422
            assert "TOP_SECRET_VALUE" not in str(exc_422.value)

        async with make_transport(500, {"detail": "DB error", "code": "database_error"}) as t:
            with pytest.raises(TrustLayerAPIError) as exc_500:
                await t.submit_trace(payload)
            assert exc_500.value.status_code == 500

    asyncio.run(run())


def test_async_timeout_connection_and_close() -> None:
    async def run() -> None:
        cfg = _make_config()
        payload, _ = _make_payload(cfg)

        async def timeout_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timeout", request=request)

        async with AsyncHTTPTransport(cfg, transport=httpx.MockTransport(timeout_handler)) as t:
            with pytest.raises(TrustLayerTransportError, match="timed out"):
                await t.submit_trace(payload)

        async def conn_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused", request=request)

        async with AsyncHTTPTransport(cfg, transport=httpx.MockTransport(conn_handler)) as t:
            with pytest.raises(TrustLayerTransportError, match="ConnectError"):
                await t.submit_trace(payload)

        transport = AsyncHTTPTransport(
            cfg,
            transport=httpx.MockTransport(lambda _r: httpx.Response(201)),
        )
        await transport.close()
        assert transport.is_closed is True
        with pytest.raises(TrustLayerStateError, match="closed"):
            await transport.submit_trace(payload)

    asyncio.run(run())
