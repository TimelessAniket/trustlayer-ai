import asyncio
import copy
import json
import logging
import sys
import uuid
from pathlib import Path
from typing import TypedDict

import httpx
import pytest
from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from trustlayer import (
    AsyncHTTPTransport,
    AsyncTrustLayer,
    TrustLayerAPIError,
    TrustLayerValidationError,
)

from trustlayer_langgraph import RedactionConfig, instrument_graph


class AsyncState(TypedDict):
    x: str


def _async_mock_transport(
    client: AsyncTrustLayer,
    calls: list[dict],
) -> AsyncHTTPTransport:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.005)
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        span_id_map = {s["span_id"]: str(uuid.uuid4()) for s in body["spans"]}
        return httpx.Response(
            201,
            json={
                "id": str(uuid.uuid4()),
                "project_id": client.config.project_id,
                "agent_id": client.config.agent_id,
                "external_trace_id": body["external_trace_id"],
                "status": body["status"],
                "span_count": len(body["spans"]),
                "llm_call_count": len(body["llm_calls"]),
                "tool_call_count": len(body["tool_calls"]),
                "span_id_map": span_id_map,
                "created_at": "2026-12-20T12:00:00Z",
            },
        )

    return AsyncHTTPTransport(client.config, transport=httpx.MockTransport(handler))


def test_async_ainvoke_nested_graph_llm_and_tool_records() -> None:
    async def run() -> None:
        @tool
        async def async_lookup(order_id: str) -> str:
            """Async order lookup."""
            await asyncio.sleep(0.005)
            return f"shipped:{order_id}"

        model = GenericFakeChatModel(
            messages=iter(
                [
                    AIMessage(
                        content="Order shipped!",
                        usage_metadata={
                            "input_tokens": 25,
                            "output_tokens": 10,
                            "total_tokens": 35,
                        },
                    )
                ]
            )
        )

        sub = StateGraph(AsyncState)

        async def inner(s: AsyncState) -> AsyncState:
            return {"x": await async_lookup.ainvoke({"order_id": s["x"]})}

        sub.add_node("inner_lookup", inner)
        sub.add_edge(START, "inner_lookup")
        sub.add_edge("inner_lookup", END)
        subgraph = sub.compile()

        outer = StateGraph(AsyncState)

        async def respond(s: AsyncState) -> AsyncState:
            reply = await model.ainvoke(s["x"])
            return {"x": str(reply.content)}

        outer.add_node("call_sub", subgraph)
        outer.add_node("respond", respond)
        outer.add_edge(START, "call_sub")
        outer.add_edge("call_sub", "respond")
        outer.add_edge("respond", END)
        graph = outer.compile()

        user_events: list[str] = []

        class UserAsyncHandler(AsyncCallbackHandler):
            async def on_chain_start(self, *_args, name=None, **_kwargs):
                if name:
                    user_events.append(name)

        user_config = {"callbacks": [UserAsyncHandler()], "metadata": {"tenant": "acme"}}
        snapshot = copy.deepcopy({"metadata": user_config["metadata"]})
        calls: list[dict] = []

        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="raise",
        ) as client:
            async with _async_mock_transport(client, calls) as transport:
                inst = instrument_graph(
                    graph,
                    client=client,
                    async_transport=transport,
                    redaction_config=RedactionConfig(
                        capture_inputs=True,
                        capture_outputs=True,
                        capture_tool_arguments=True,
                        capture_tool_results=True,
                    ),
                )
                result = await inst.ainvoke({"x": "ORD-42"}, config=user_config)

        assert result == {"x": "Order shipped!"}
        assert len(user_config["callbacks"]) == 1
        assert user_config["metadata"] == snapshot["metadata"]
        assert "LangGraph" in user_events and "respond" in user_events
        assert len(calls) == 1

        payload = calls[0]
        assert payload["status"] == "completed"
        assert len(payload["llm_calls"]) == 1
        assert payload["llm_calls"][0]["total_tokens"] == 35
        assert payload["llm_calls"][0]["response_metadata"]["usage_reported"] is True
        assert len(payload["tool_calls"]) == 1
        assert payload["tool_calls"][0]["tool_name"] == "async_lookup"
        assert payload["tool_calls"][0]["arguments"] == {"order_id": "ORD-42"}
        assert payload["tool_calls"][0]["result"] == {"value": "shipped:ORD-42"}

        # Phase 3A contract check
        backend_dir = Path(__file__).resolve().parents[3] / "backend"
        if backend_dir.exists():
            sys.path.insert(0, str(backend_dir))
            try:
                schema = pytest.importorskip("app.schemas.trace_ingestion")
            finally:
                if str(backend_dir) in sys.path:
                    sys.path.remove(str(backend_dir))
            parsed = schema.TraceIngestRequest.model_validate(payload)
            assert len(parsed.llm_calls) == 1
            assert len(parsed.tool_calls) == 1

    asyncio.run(run())


def test_concurrent_async_ainvoke_isolation() -> None:
    async def run() -> None:
        @tool
        async def echo_tool(tag: str) -> str:
            """Echo tool."""
            await asyncio.sleep(0.005)
            return f"ok:{tag}"

        g = StateGraph(AsyncState)

        async def node(s: AsyncState) -> AsyncState:
            return {"x": await echo_tool.ainvoke({"tag": s["x"]})}

        g.add_node("work", node)
        g.add_edge(START, "work")
        g.add_edge("work", END)
        graph = g.compile()

        calls: list[dict] = []
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="raise",
        ) as client:
            async with _async_mock_transport(client, calls) as transport:
                inst = instrument_graph(
                    graph,
                    client=client,
                    async_transport=transport,
                    redaction_config=RedactionConfig(
                        capture_tool_arguments=True,
                        capture_tool_results=True,
                    ),
                )

                async def run_one(idx: int) -> dict:
                    return await inst.ainvoke(
                        {"x": f"task-{idx}"},
                        config={"metadata": {"trustlayer_external_trace_id": f"async-{idx}"}},
                    )

                results = await asyncio.gather(*(run_one(i) for i in range(5)))

        assert [r["x"] for r in results] == [f"ok:task-{i}" for i in range(5)]
        assert len(calls) == 5
        assert {c["external_trace_id"] for c in calls} == {f"async-{i}" for i in range(5)}
        for body in calls:
            assert len(body["tool_calls"]) == 1
            idx = body["external_trace_id"].split("-")[1]
            assert body["tool_calls"][0]["arguments"] == {"tag": f"task-{idx}"}

    asyncio.run(run())


def test_async_error_policies_exception_preservation_and_cancellation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run() -> None:
        g_fail = StateGraph(AsyncState)

        async def boom(_s: AsyncState) -> AsyncState:
            raise ValueError("async boom")

        g_fail.add_node("boom", boom)
        g_fail.add_edge(START, "boom")
        g_fail.add_edge("boom", END)
        failing_graph = g_fail.compile()

        g_ok = StateGraph(AsyncState)

        async def ok(s: AsyncState) -> AsyncState:
            return {"x": s["x"] + "!"}

        g_ok.add_node("ok", ok)
        g_ok.add_edge(START, "ok")
        g_ok.add_edge("ok", END)
        ok_graph = g_ok.compile()

        g_slow = StateGraph(AsyncState)

        async def slow(s: AsyncState) -> AsyncState:
            await asyncio.sleep(5)
            return s

        g_slow.add_node("slow", slow)
        g_slow.add_edge(START, "slow")
        g_slow.add_edge("slow", END)
        slow_graph = g_slow.compile()

        async def server_error(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(500, json={"detail": "DB down", "code": "database_error"})

        caplog.set_level(logging.WARNING, logger="trustlayer_langgraph")

        # Original exception preserved even with on_error="raise"
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="raise",
        ) as client:
            async with AsyncHTTPTransport(
                client.config,
                transport=httpx.MockTransport(server_error),
            ) as t:
                inst = instrument_graph(failing_graph, client=client, async_transport=t)
                with pytest.raises(ValueError, match="async boom"):
                    await inst.ainvoke({"x": "SECRET_ASYNC_PROMPT"})
        assert "SECRET_ASYNC_PROMPT" not in caplog.text

        # on_error="log" suppresses telemetry failure
        caplog.clear()
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="log",
        ) as client:
            async with AsyncHTTPTransport(
                client.config,
                transport=httpx.MockTransport(server_error),
            ) as t:
                inst = instrument_graph(ok_graph, client=client, async_transport=t)
                assert await inst.ainvoke({"x": "hi"}) == {"x": "hi!"}
        assert "TrustLayerAPIError" in caplog.text

        # on_error="ignore" stays silent
        caplog.clear()
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="ignore",
        ) as client:
            async with AsyncHTTPTransport(
                client.config,
                transport=httpx.MockTransport(server_error),
            ) as t:
                inst = instrument_graph(ok_graph, client=client, async_transport=t)
                assert await inst.ainvoke({"x": "hi"}) == {"x": "hi!"}
        assert caplog.text == ""

        # on_error="raise" propagates on successful run
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="raise",
        ) as client:
            async with AsyncHTTPTransport(
                client.config,
                transport=httpx.MockTransport(server_error),
            ) as t:
                inst = instrument_graph(ok_graph, client=client, async_transport=t)
                with pytest.raises(TrustLayerAPIError):
                    await inst.ainvoke({"x": "hi"})

        # Cancellation propagates cleanly without attempting network submission
        calls: list[dict] = []
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="raise",
        ) as client:
            async with _async_mock_transport(client, calls) as t:
                inst = instrument_graph(slow_graph, client=client, async_transport=t)
                task = asyncio.create_task(inst.ainvoke({"x": "wait"}))
                await asyncio.sleep(0.05)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
        assert calls == []

        # Wrong client rejected
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
        ) as client:
            inst = instrument_graph(ok_graph, client=client)
            with pytest.raises(TrustLayerValidationError, match="TrustLayer"):
                inst.invoke({"x": "hi"})

    asyncio.run(run())
