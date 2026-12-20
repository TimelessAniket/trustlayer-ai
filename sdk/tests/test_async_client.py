import asyncio
import json
import logging
import uuid
from decimal import Decimal

import httpx
import pytest

from trustlayer import (
    AsyncTrustLayer,
    SpanStatus,
    SpanType,
    ToolCallStatus,
    TraceStatus,
    TrustLayerAPIError,
    TrustLayerStateError,
    TrustLayerTransportError,
)
from trustlayer.context import get_current_span_id, get_span_stack


def _async_ok_handler(project_id: str, agent_id: str, calls: list[dict]) -> httpx.MockTransport:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.005)
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        span_id_map = {span["span_id"]: str(uuid.uuid4()) for span in body["spans"]}
        return httpx.Response(
            201,
            json={
                "id": str(uuid.uuid4()),
                "project_id": project_id,
                "agent_id": agent_id,
                "external_trace_id": body["external_trace_id"],
                "status": body["status"],
                "span_count": len(body["spans"]),
                "llm_call_count": len(body["llm_calls"]),
                "tool_call_count": len(body["tool_calls"]),
                "span_id_map": span_id_map,
                "created_at": "2026-12-20T10:00:02Z",
            },
        )

    return httpx.MockTransport(handler)


def test_async_auto_submit_nested_spans_and_recorders() -> None:
    async def run() -> None:
        project_id, agent_id = str(uuid.uuid4()), str(uuid.uuid4())
        calls: list[dict] = []

        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=project_id,
            agent_id=agent_id,
            transport=_async_ok_handler(project_id, agent_id, calls),
        ) as client:
            async with client.trace(
                external_trace_id="async-run-001",
                input_data={"query": "Hello"},
            ) as trace:
                async with trace.span("agent-processing", span_type=SpanType.AGENT) as root:
                    root.set_input({"query": "Hello"})
                    async with trace.span("llm-step", span_type=SpanType.LLM) as llm_span:
                        assert llm_span.parent_span_id == root.span_id
                        llm_span.record_llm_call(
                            provider="openai",
                            model_name="gpt-4o-mini",
                            input_tokens=30,
                            output_tokens=12,
                            estimated_cost=Decimal("0.000040"),
                        )
                        async with trace.span("tool-step", span_type=SpanType.TOOL) as tool_span:
                            assert tool_span.parent_span_id == llm_span.span_id
                            tool_span.record_tool_call(
                                tool_name="fetch_profile",
                                arguments={"user": "u-1"},
                                result={"tier": "pro"},
                                status=ToolCallStatus.COMPLETED,
                            )
                    assert get_current_span_id() == root.span_id
                trace.set_output({"answer": "Done"})

        assert get_span_stack() == ()
        assert trace.is_submitted is True
        assert trace.result is not None
        assert trace.result.span_count == 3
        assert trace.result.llm_call_count == 1
        assert trace.result.tool_call_count == 1
        assert len(calls) == 1

    asyncio.run(run())


def test_async_manual_submit_discard_double_submit_and_close() -> None:
    async def run() -> None:
        project_id, agent_id = str(uuid.uuid4()), str(uuid.uuid4())
        calls: list[dict] = []

        client = AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=project_id,
            agent_id=agent_id,
            transport=_async_ok_handler(project_id, agent_id, calls),
        )
        t1 = client.start_trace(external_trace_id="async-manual-1")
        async with t1.span("work", span_type=SpanType.CHAIN):
            pass
        t1.finish()
        with pytest.raises(TrustLayerStateError, match="asubmit"):
            t1.submit()
        receipt = await t1.asubmit()
        assert receipt is not None
        assert t1.is_submitted is True

        # Double submission rejected
        with pytest.raises(TrustLayerStateError, match="already been submitted"):
            await t1.asubmit()

        # Discard cancels auto-submit
        async with client.trace(external_trace_id="async-discard-1", auto_submit=True) as t2:
            async with t2.span("tmp"):
                pass
            t2.discard()
        assert t2.is_discarded is True
        assert t2.is_submitted is False
        assert len(calls) == 1

        await client.close()
        assert client.is_closed is True
        with pytest.raises(TrustLayerStateError, match="closed"):
            client.trace()

    asyncio.run(run())


def test_async_error_policies_and_original_exception_preservation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run() -> None:
        project_id, agent_id = str(uuid.uuid4()), str(uuid.uuid4())
        secret_input = "ULTRA_SECRET_ASYNC_PROMPT"

        async def fail_handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, json={"detail": "Server error", "code": "database_error"})

        # log policy does not leak payloads
        caplog.set_level(logging.WARNING, logger="trustlayer")
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=project_id,
            agent_id=agent_id,
            on_error="log",
            transport=httpx.MockTransport(fail_handler),
        ) as client:
            async with client.trace(
                external_trace_id="async-log-1",
                input_data={"prompt": secret_input},
            ) as trace:
                pass
            assert trace.is_submitted is False
        assert "async-log-1" in caplog.text
        assert secret_input not in caplog.text

        # ignore policy stays silent
        caplog.clear()
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=project_id,
            agent_id=agent_id,
            on_error="ignore",
            transport=httpx.MockTransport(fail_handler),
        ) as client:
            async with client.trace(external_trace_id="async-ignore-1") as trace:
                pass
            assert trace.is_submitted is False
        assert caplog.text == ""

        # raise policy propagates API error
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=project_id,
            agent_id=agent_id,
            on_error="raise",
            transport=httpx.MockTransport(fail_handler),
        ) as client:
            with pytest.raises(TrustLayerAPIError) as exc_info:
                async with client.trace(external_trace_id="async-raise-1"):
                    pass
            assert exc_info.value.status_code == 500

        # Original exception preserved even when on_error="raise" and transport times out
        async def timeout_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timeout", request=request)

        caplog.clear()
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=project_id,
            agent_id=agent_id,
            on_error="raise",
            transport=httpx.MockTransport(timeout_handler),
        ) as client:
            with pytest.raises(RuntimeError, match="async agent boom"):
                async with client.trace(external_trace_id="async-err-preserve") as trace:
                    async with trace.span("failing-step") as s:
                        raise RuntimeError("async agent boom")

        assert s.status is SpanStatus.FAILED
        assert trace.status is TraceStatus.FAILED
        assert trace.is_submitted is False
        assert TrustLayerTransportError.__name__ in caplog.text
        assert get_span_stack() == ()

    asyncio.run(run())


def test_concurrent_async_tasks_isolation_and_submission() -> None:
    async def run() -> None:
        project_id, agent_id = str(uuid.uuid4()), str(uuid.uuid4())
        calls: list[dict] = []

        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=project_id,
            agent_id=agent_id,
            on_error="raise",
            transport=_async_ok_handler(project_id, agent_id, calls),
        ) as client:
            async def execute_agent(idx: int, delay: float) -> str:
                ext_id = f"concurrent-{idx}"
                async with client.trace(external_trace_id=ext_id) as trace:
                    async with trace.span(f"root-{idx}", span_type=SpanType.AGENT) as root:
                        await asyncio.sleep(delay)
                        async with trace.span(f"child-{idx}", span_type=SpanType.TOOL) as child:
                            assert child.parent_span_id == root.span_id
                            await asyncio.sleep(delay)
                            child.record_tool_call(
                                tool_name=f"tool_{idx}",
                                arguments={"idx": idx},
                                result={"done": True},
                            )
                assert trace.result is not None
                return trace.result.external_trace_id or ""

            results = await asyncio.gather(
                execute_agent(1, 0.015),
                execute_agent(2, 0.005),
                execute_agent(3, 0.010),
            )

        assert set(results) == {"concurrent-1", "concurrent-2", "concurrent-3"}
        assert len(calls) == 3
        for body in calls:
            assert len(body["spans"]) == 2
            root_span, child_span = body["spans"]
            assert root_span["parent_span_id"] is None
            assert child_span["parent_span_id"] == root_span["span_id"]
        assert get_span_stack() == ()

    asyncio.run(run())
