"""Deterministic tests for sync and async LangGraph streaming instrumentation."""

import asyncio
import copy
import json
import logging
import sys
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import TypedDict

import httpx
import pytest
from langchain_core.callbacks import AsyncCallbackHandler, BaseCallbackHandler
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from trustlayer import (
    AsyncHTTPTransport,
    AsyncTrustLayer,
    HTTPTransport,
    TrustLayer,
    TrustLayerAPIError,
    TrustLayerValidationError,
)

from trustlayer_langgraph import RedactionConfig, instrument_graph


class StreamState(TypedDict):
    value: str


def _receipt_response(project_id: str, agent_id: str, body: dict) -> httpx.Response:
    span_id_map = {s["span_id"]: str(uuid.uuid4()) for s in body["spans"]}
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
            "created_at": "2026-12-20T12:00:00Z",
        },
    )


def _sync_mock_transport(client: TrustLayer, calls: list[dict]) -> HTTPTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        return _receipt_response(client.config.project_id, client.config.agent_id, body)

    return HTTPTransport(client.config, transport=httpx.MockTransport(handler))


def _async_mock_transport(client: AsyncTrustLayer, calls: list[dict]) -> AsyncHTTPTransport:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.002)
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        return _receipt_response(client.config.project_id, client.config.agent_id, body)

    return AsyncHTTPTransport(client.config, transport=httpx.MockTransport(handler))


def _validate_phase3a_contract(payload: dict) -> None:
    backend_dir = Path(__file__).resolve().parents[3] / "backend"
    if not backend_dir.exists():
        return
    sys.path.insert(0, str(backend_dir))
    try:
        schema = pytest.importorskip("app.schemas.trace_ingestion")
    finally:
        if str(backend_dir) in sys.path:
            sys.path.remove(str(backend_dir))
    schema.TraceIngestRequest.model_validate(payload)


def _build_sync_multi_node_graph():
    @tool
    def lookup_status(order_id: str) -> str:
        """Look up an order status."""
        return f"in_transit:{order_id}"

    model = GenericFakeChatModel(
        messages=iter(
            [
                AIMessage(
                    content="Your package is in transit.",
                    usage_metadata={
                        "input_tokens": 12,
                        "output_tokens": 8,
                        "total_tokens": 20,
                    },
                )
            ]
        )
    )

    g = StateGraph(StreamState)
    g.add_node("lookup", lambda s: {"value": lookup_status.invoke({"order_id": s["value"]})})
    g.add_node("respond", lambda s: {"value": str(model.invoke(s["value"]).content)})
    g.add_edge(START, "lookup")
    g.add_edge("lookup", "respond")
    g.add_edge("respond", END)
    return g.compile()


def _build_async_multi_node_graph():
    @tool
    async def async_lookup(order_id: str) -> str:
        """Async order lookup."""
        await asyncio.sleep(0.002)
        return f"delivered:{order_id}"

    model = GenericFakeChatModel(
        messages=iter(
            [
                AIMessage(
                    content="Your package was delivered.",
                    usage_metadata={
                        "input_tokens": 15,
                        "output_tokens": 7,
                        "total_tokens": 22,
                    },
                )
            ]
        )
    )

    g = StateGraph(StreamState)

    async def lookup_node(s: StreamState) -> StreamState:
        return {"value": await async_lookup.ainvoke({"order_id": s["value"]})}

    async def respond_node(s: StreamState) -> StreamState:
        reply = await model.ainvoke(s["value"])
        return {"value": str(reply.content)}

    g.add_node("lookup", lookup_node)
    g.add_node("respond", respond_node)
    g.add_edge(START, "lookup")
    g.add_edge("lookup", "respond")
    g.add_edge("respond", END)
    return g.compile()


def test_sync_stream_normal_completion_order_privacy_and_callbacks() -> None:
    graph = _build_sync_multi_node_graph()
    calls: list[dict] = []
    user_events: list[str] = []

    class UserHandler(BaseCallbackHandler):
        def on_chain_start(self, *_args, name=None, **_kwargs) -> None:
            if name:
                user_events.append(name)

    user_config = {"callbacks": [UserHandler()], "metadata": {"tenant": "acme"}}
    snapshot = copy.deepcopy({"metadata": user_config["metadata"]})

    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        on_error="raise",
    ) as client:
        with _sync_mock_transport(client, calls) as transport:
            inst = instrument_graph(graph, client=client, transport=transport)
            gen = inst.stream({"value": "ORD-9"}, config=user_config, stream_mode="updates")
            first = next(gen)
            # Trace must not be submitted before the stream reaches a terminal state.
            assert calls == []
            rest = list(gen)

    chunks = [first, *rest]
    assert chunks == [
        {"lookup": {"value": "in_transit:ORD-9"}},
        {"respond": {"value": "Your package is in transit."}},
    ]
    assert len(user_config["callbacks"]) == 1
    assert user_config["metadata"] == snapshot["metadata"]
    assert "LangGraph" in user_events and "lookup" in user_events and "respond" in user_events
    assert len(calls) == 1

    payload = calls[0]
    assert payload["status"] == "completed"
    # Default RedactionConfig disables payload capture.
    assert payload["input_data"] is None
    assert payload["output_data"] is None
    assert len(payload["llm_calls"]) == 1
    assert payload["llm_calls"][0]["total_tokens"] == 20
    assert len(payload["tool_calls"]) == 1
    assert payload["tool_calls"][0]["tool_name"] == "lookup_status"
    assert payload["tool_calls"][0]["arguments"] == {}
    assert payload["tool_calls"][0]["result"] is None
    _validate_phase3a_contract(payload)


def test_sync_stream_failure_and_early_close() -> None:
    calls: list[dict] = []
    closed_underlying = False

    class FakeCloseGraph:
        def invoke(self, _inp, config=None, **_kw):
            return {}

        def stream(self, _inp, config=None, **_kw) -> Iterator[dict]:
            nonlocal closed_underlying
            handler = config["callbacks"][0]
            run_id = uuid.uuid4()
            handler.on_chain_start(None, {"value": "start"}, run_id=run_id, name="LangGraph")
            try:
                yield {"step": 1}
                yield {"step": 2}
            finally:
                closed_underlying = True

    g_fail = StateGraph(StreamState)
    g_fail.add_node("step1", lambda s: {"value": s["value"] + ":ok"})
    g_fail.add_node("boom", lambda _s: (_ for _ in ()).throw(RuntimeError("sync stream boom")))
    g_fail.add_edge(START, "step1")
    g_fail.add_edge("step1", "boom")
    g_fail.add_edge("boom", END)
    failing_graph = g_fail.compile()

    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        on_error="raise",
    ) as client:
        with _sync_mock_transport(client, calls) as transport:
            # 1) Early close on fake iterator
            inst_close = instrument_graph(FakeCloseGraph(), client=client, transport=transport)
            gen = inst_close.stream({"value": "hi"})
            assert next(gen) == {"step": 1}
            gen.close()

            # 2) Early close on real LangGraph
            g_two = StateGraph(StreamState)
            g_two.add_node("a", lambda s: {"value": s["value"] + "a"})
            g_two.add_node("b", lambda s: {"value": s["value"] + "b"})
            g_two.add_edge(START, "a")
            g_two.add_edge("a", "b")
            g_two.add_edge("b", END)
            inst_real = instrument_graph(g_two.compile(), client=client, transport=transport)
            real_gen = inst_real.stream({"value": "x"})
            assert next(real_gen) == {"a": {"value": "xa"}}
            real_gen.close()

            # 3) Graph exception during stream
            inst_fail = instrument_graph(failing_graph, client=client, transport=transport)
            with pytest.raises(RuntimeError, match="sync stream boom"):
                list(inst_fail.stream({"value": "go"}))

    assert closed_underlying is True
    assert len(calls) == 3

    for closed_payload in (calls[0], calls[1]):
        assert closed_payload["status"] == "failed"
        assert "StreamInterrupted" in closed_payload["error_message"]
        root_spans = [s for s in closed_payload["spans"] if s["parent_span_id"] is None]
        assert len(root_spans) == 1
        assert root_spans[0]["metadata"]["interrupted"] is True
        assert root_spans[0]["metadata"]["interruption_reason"]
        _validate_phase3a_contract(closed_payload)

    fail_payload = calls[2]
    assert fail_payload["status"] == "failed"
    assert "sync stream boom" in fail_payload["error_message"]
    _validate_phase3a_contract(fail_payload)


def test_sync_stream_error_policies(caplog: pytest.LogCaptureFixture) -> None:
    g = StateGraph(StreamState)
    g.add_node("ok", lambda s: {"value": s["value"] + "!"})
    g.add_edge(START, "ok")
    g.add_edge("ok", END)
    ok_graph = g.compile()

    def server_error(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"detail": "DB down", "code": "database_error"})

    caplog.set_level(logging.WARNING, logger="trustlayer_langgraph")

    # on_error="log"
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        on_error="log",
    ) as client:
        with HTTPTransport(client.config, transport=httpx.MockTransport(server_error)) as t:
            inst = instrument_graph(ok_graph, client=client, transport=t)
            assert list(inst.stream({"value": "hi"})) == [{"ok": {"value": "hi!"}}]
    assert "TrustLayerAPIError" in caplog.text

    # on_error="ignore"
    caplog.clear()
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        on_error="ignore",
    ) as client:
        with HTTPTransport(client.config, transport=httpx.MockTransport(server_error)) as t:
            inst = instrument_graph(ok_graph, client=client, transport=t)
            assert list(inst.stream({"value": "hi"})) == [{"ok": {"value": "hi!"}}]
    assert caplog.text == ""

    # on_error="raise"
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        on_error="raise",
    ) as client:
        with HTTPTransport(client.config, transport=httpx.MockTransport(server_error)) as t:
            inst = instrument_graph(ok_graph, client=client, transport=t)
            with pytest.raises(TrustLayerAPIError):
                list(inst.stream({"value": "hi"}))


def test_async_astream_normal_concurrent_and_callbacks() -> None:
    async def run() -> None:
        graph = _build_async_multi_node_graph()
        calls: list[dict] = []
        user_events: list[str] = []

        class UserAsyncHandler(AsyncCallbackHandler):
            async def on_chain_start(self, *_args, name=None, **_kwargs) -> None:
                if name:
                    user_events.append(name)

        user_config = {"callbacks": [UserAsyncHandler()], "metadata": {"env": "test"}}
        snapshot = copy.deepcopy({"metadata": user_config["metadata"]})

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
                agen = inst.astream({"value": "ORD-77"}, config=user_config)
                first = await agen.__anext__()
                assert calls == []
                chunks = [first, *[c async for c in agen]]

        assert chunks == [
            {"lookup": {"value": "delivered:ORD-77"}},
            {"respond": {"value": "Your package was delivered."}},
        ]
        assert len(user_config["callbacks"]) == 1
        assert user_config["metadata"] == snapshot["metadata"]
        assert "LangGraph" in user_events and "lookup" in user_events
        assert len(calls) == 1
        payload = calls[0]
        assert payload["status"] == "completed"
        assert len(payload["llm_calls"]) == 1
        assert payload["llm_calls"][0]["total_tokens"] == 22
        assert len(payload["tool_calls"]) == 1
        assert payload["tool_calls"][0]["arguments"] == {"order_id": "ORD-77"}
        assert payload["tool_calls"][0]["result"] == {"value": "delivered:ORD-77"}
        _validate_phase3a_contract(payload)

        # Concurrent astream isolation
        @tool
        async def echo_stream(tag: str) -> str:
            """Echo tag."""
            await asyncio.sleep(0.003)
            return f"echo:{tag}"

        cg = StateGraph(StreamState)

        async def work(s: StreamState) -> StreamState:
            return {"value": await echo_stream.ainvoke({"tag": s["value"]})}

        cg.add_node("work", work)
        cg.add_edge(START, "work")
        cg.add_edge("work", END)
        cgraph = cg.compile()

        conc_calls: list[dict] = []
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="raise",
        ) as client:
            async with _async_mock_transport(client, conc_calls) as transport:
                inst = instrument_graph(
                    cgraph,
                    client=client,
                    async_transport=transport,
                    redaction_config=RedactionConfig(capture_tool_arguments=True),
                )

                async def consume(idx: int) -> list[dict]:
                    cfg = {"metadata": {"trustlayer_external_trace_id": f"astream-{idx}"}}
                    return [c async for c in inst.astream({"value": f"t-{idx}"}, config=cfg)]

                results = await asyncio.gather(*(consume(i) for i in range(4)))

        assert [r[-1]["work"]["value"] for r in results] == [f"echo:t-{i}" for i in range(4)]
        assert len(conc_calls) == 4
        assert {c["external_trace_id"] for c in conc_calls} == {f"astream-{i}" for i in range(4)}
        for body in conc_calls:
            idx = body["external_trace_id"].split("-")[1]
            assert body["tool_calls"][0]["arguments"] == {"tag": f"t-{idx}"}

    asyncio.run(run())


def test_async_astream_failure_early_close_and_cancellation() -> None:
    async def run() -> None:
        calls: list[dict] = []
        closed_underlying = False

        class FakeAsyncCloseGraph:
            async def ainvoke(self, _inp, config=None, **_kw):
                return {}

            async def astream(self, _inp, config=None, **_kw) -> AsyncIterator[dict]:
                nonlocal closed_underlying
                handler = config["callbacks"][0]
                run_id = uuid.uuid4()
                await handler.on_chain_start(
                    None,
                    {"value": "start"},
                    run_id=run_id,
                    name="LangGraph",
                )
                try:
                    yield {"chunk": 1}
                    yield {"chunk": 2}
                finally:
                    closed_underlying = True

        g_fail = StateGraph(StreamState)

        async def boom(_s: StreamState) -> StreamState:
            raise ValueError("astream boom")

        g_fail.add_node("boom", boom)
        g_fail.add_edge(START, "boom")
        g_fail.add_edge("boom", END)
        failing_graph = g_fail.compile()

        g_slow = StateGraph(StreamState)

        async def slow(s: StreamState) -> StreamState:
            await asyncio.sleep(5)
            return s

        g_slow.add_node("slow", slow)
        g_slow.add_edge(START, "slow")
        g_slow.add_edge("slow", END)
        slow_graph = g_slow.compile()

        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="raise",
        ) as client:
            async with _async_mock_transport(client, calls) as transport:
                # 1) Early aclose()
                inst_close = instrument_graph(
                    FakeAsyncCloseGraph(),
                    client=client,
                    async_transport=transport,
                )
                agen = inst_close.astream({"value": "hi"})
                assert await agen.__anext__() == {"chunk": 1}
                await agen.aclose()

                # 2) Graph exception
                inst_fail = instrument_graph(
                    failing_graph,
                    client=client,
                    async_transport=transport,
                )
                with pytest.raises(ValueError, match="astream boom"):
                    _ = [c async for c in inst_fail.astream({"value": "go"})]

        assert closed_underlying is True
        assert len(calls) == 2
        assert calls[0]["status"] == "failed"
        assert "StreamInterrupted" in calls[0]["error_message"]
        root = next(s for s in calls[0]["spans"] if s["parent_span_id"] is None)
        assert root["metadata"]["interrupted"] is True
        assert calls[1]["status"] == "failed"
        assert "astream boom" in calls[1]["error_message"]

        # 3) Cancellation propagates cleanly without network submission
        cancel_calls: list[dict] = []
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="raise",
        ) as client:
            async with _async_mock_transport(client, cancel_calls) as transport:
                inst_slow = instrument_graph(
                    slow_graph,
                    client=client,
                    async_transport=transport,
                )

                async def consume_slow() -> None:
                    async for _ in inst_slow.astream({"value": "wait"}):
                        pass

                task = asyncio.create_task(consume_slow())
                await asyncio.sleep(0.05)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task

        assert cancel_calls == []

    asyncio.run(run())


def test_async_astream_events_v2_no_duplication_and_lifecycle() -> None:
    async def run() -> None:
        graph = _build_async_multi_node_graph()
        calls: list[dict] = []

        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="raise",
        ) as client:
            async with _async_mock_transport(client, calls) as transport:
                inst = instrument_graph(graph, client=client, async_transport=transport)
                events = [
                    e
                    async for e in inst.astream_events(
                        {"value": "ORD-88"},
                        version="v2",
                    )
                ]

        assert len(events) > 4
        assert any(e.get("event") == "on_chain_start" for e in events)
        assert any(e.get("event") == "on_chain_end" for e in events)
        # Exactly one trace submitted despite many stream events.
        assert len(calls) == 1
        payload = calls[0]
        assert payload["status"] == "completed"
        # No duplication between stream events and callback handler.
        assert len(payload["llm_calls"]) == 1
        assert len(payload["tool_calls"]) == 1
        span_ids = [s["span_id"] for s in payload["spans"]]
        assert len(span_ids) == len(set(span_ids))
        _validate_phase3a_contract(payload)

        # Early aclose() and filtering kwargs forwarding
        graph2 = _build_async_multi_node_graph()
        close_calls: list[dict] = []
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="raise",
        ) as client:
            async with _async_mock_transport(client, close_calls) as transport:
                inst2 = instrument_graph(graph2, client=client, async_transport=transport)
                agen = inst2.astream_events(
                    {"value": "ORD-99"},
                    version="v2",
                    include_names=["lookup"],
                )
                first_ev = await agen.__anext__()
                assert first_ev["name"] == "lookup"
                await agen.aclose()

        assert len(close_calls) == 1
        assert close_calls[0]["status"] == "failed"
        assert "StreamInterrupted" in close_calls[0]["error_message"]

        # Unsupported version='v3' surfaces LangChain's error cleanly without unawaited coroutine
        v3_calls: list[dict] = []
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
            on_error="raise",
        ) as client:
            async with _async_mock_transport(client, v3_calls) as transport:
                inst3 = instrument_graph(graph2, client=client, async_transport=transport)
                with pytest.raises((NotImplementedError, ValueError)):
                    _ = [e async for e in inst3.astream_events({"value": "x"}, version="v3")]
        assert len(v3_calls) == 1
        assert v3_calls[0]["status"] == "failed"

    asyncio.run(run())


def test_wrong_client_rejected_eagerly_on_streaming_methods() -> None:
    graph = _build_sync_multi_node_graph()

    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
    ) as sync_client:
        inst = instrument_graph(graph, client=sync_client)
        with pytest.raises(TrustLayerValidationError, match="AsyncTrustLayer"):
            inst.astream({"value": "hi"})
        with pytest.raises(TrustLayerValidationError, match="AsyncTrustLayer"):
            inst.astream_events({"value": "hi"})

    async def check_async() -> None:
        async with AsyncTrustLayer(
            api_url="http://localhost:8000",
            project_id=str(uuid.uuid4()),
            agent_id=str(uuid.uuid4()),
        ) as async_client:
            inst = instrument_graph(graph, client=async_client)
            with pytest.raises(TrustLayerValidationError, match="TrustLayer"):
                inst.stream({"value": "hi"})

    asyncio.run(check_async())
