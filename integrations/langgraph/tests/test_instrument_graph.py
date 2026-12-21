import asyncio
import copy
import json
import logging
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TypedDict

import httpx
import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langgraph.graph import END, START, StateGraph
from trustlayer import HTTPTransport, TrustLayer, TrustLayerAPIError, TrustLayerValidationError

from trustlayer_langgraph import RedactionConfig, instrument_graph


class MsgState(TypedDict):
    messages: list[str]


def _build_simple_graph():
    g = StateGraph(MsgState)
    g.add_node("reply", lambda s: {"messages": [*s["messages"], "Order is on the way."]})
    g.add_edge(START, "reply")
    g.add_edge("reply", END)
    return g.compile()


def _mock_transport(client: TrustLayer, calls: list[dict]) -> HTTPTransport:
    def handler(request: httpx.Request) -> httpx.Response:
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

    return HTTPTransport(client.config, transport=httpx.MockTransport(handler))


def test_instrument_graph_preserves_graph_config_and_callbacks() -> None:
    graph = _build_simple_graph()
    calls: list[dict] = []
    user_events: list[str] = []

    class UserHandler(BaseCallbackHandler):
        def on_chain_start(self, *_args, name=None, **_kwargs):
            if name:
                user_events.append(name)

    user_handler = UserHandler()
    user_config = {"callbacks": [user_handler], "metadata": {"custom_key": "keep-me"}}
    config_snapshot = copy.deepcopy({"metadata": user_config["metadata"]})

    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
    ) as client:
        with _mock_transport(client, calls) as transport:
            instrumented = instrument_graph(
                graph,
                client=client,
                transport=transport,
                redaction_config=RedactionConfig(capture_inputs=True, capture_outputs=True),
            )
            result = instrumented.invoke(
                {"messages": ["Where is my order?"]},
                config=user_config,
            )

    assert result == {"messages": ["Where is my order?", "Order is on the way."]}
    # Original config and callbacks list were not mutated
    assert user_config["callbacks"] == [user_handler]
    assert user_config["metadata"] == config_snapshot["metadata"]
    assert "LangGraph" in user_events and "reply" in user_events
    assert len(calls) == 1
    payload = calls[0]
    assert payload["status"] == "completed"
    assert len(payload["spans"]) == 2
    assert payload["input_data"] == {"messages": ["Where is my order?"]}
    assert payload["output_data"] == {"messages": ["Where is my order?", "Order is on the way."]}

    # Optional Phase 3A backend contract validation
    backend_dir = Path(__file__).resolve().parents[3] / "backend"
    if backend_dir.exists():
        sys.path.insert(0, str(backend_dir))
        try:
            schema = pytest.importorskip("app.schemas.trace_ingestion")
        finally:
            if str(backend_dir) in sys.path:
                sys.path.remove(str(backend_dir))
        parsed = schema.TraceIngestRequest.model_validate(payload)
        assert len(parsed.spans) == 2


def test_concurrent_sync_invocations_remain_isolated() -> None:
    graph = _build_simple_graph()
    calls: list[dict] = []

    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        on_error="raise",
    ) as client:
        with _mock_transport(client, calls) as transport:
            instrumented = instrument_graph(graph, client=client, transport=transport)

            def run_one(idx: int) -> dict:
                return instrumented.invoke(
                    {"messages": [f"msg-{idx}"]},
                    config={"metadata": {"trustlayer_external_trace_id": f"ext-thread-{idx}"}},
                )

            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(run_one, range(6)))

    assert len(results) == 6
    assert len(calls) == 6
    ext_ids = {c["external_trace_id"] for c in calls}
    assert ext_ids == {f"ext-thread-{i}" for i in range(6)}
    for body in calls:
        assert len(body["spans"]) == 2


def test_graph_exception_propagates_and_error_policies_apply(
    caplog: pytest.LogCaptureFixture,
) -> None:
    g = StateGraph(MsgState)
    g.add_node("boom", lambda _s: (_ for _ in ()).throw(RuntimeError("graph failed")))
    g.add_edge(START, "boom")
    g.add_edge("boom", END)
    failing_graph = g.compile()
    ok_graph = _build_simple_graph()

    def server_error(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"detail": "DB down", "code": "database_error"})

    caplog.set_level(logging.WARNING, logger="trustlayer_langgraph")

    # Graph exception must NOT be masked even with on_error="raise"
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        on_error="raise",
    ) as client:
        with HTTPTransport(client.config, transport=httpx.MockTransport(server_error)) as t:
            inst = instrument_graph(failing_graph, client=client, transport=t)
            with pytest.raises(RuntimeError, match="graph failed"):
                inst.invoke({"messages": ["SECRET_PROMPT_NEVER_LOG"]})
    assert "SECRET_PROMPT_NEVER_LOG" not in caplog.text

    # on_error="log" suppresses telemetry failure on normal run
    caplog.clear()
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        on_error="log",
    ) as client:
        with HTTPTransport(client.config, transport=httpx.MockTransport(server_error)) as t:
            inst = instrument_graph(ok_graph, client=client, transport=t)
            res = inst.invoke({"messages": ["hi"]})
    assert res == {"messages": ["hi", "Order is on the way."]}
    assert "TrustLayerAPIError" in caplog.text

    # on_error="ignore" stays silent
    caplog.clear()
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        on_error="ignore",
    ) as client:
        with HTTPTransport(client.config, transport=httpx.MockTransport(server_error)) as t:
            inst = instrument_graph(ok_graph, client=client, transport=t)
            assert inst.invoke({"messages": ["hi"]})["messages"][-1] == "Order is on the way."
    assert caplog.text == ""

    # on_error="raise" propagates telemetry error on normal run
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        on_error="raise",
    ) as client:
        with HTTPTransport(client.config, transport=httpx.MockTransport(server_error)) as t:
            inst = instrument_graph(ok_graph, client=client, transport=t)
            with pytest.raises(TrustLayerAPIError):
                inst.invoke({"messages": ["hi"]})


def test_wrong_client_and_invalid_graph_fail_explicitly() -> None:
    graph = _build_simple_graph()
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
    ) as client:
        inst = instrument_graph(graph, client=client)
        with pytest.raises(TrustLayerValidationError, match="AsyncTrustLayer"):
            asyncio.run(inst.ainvoke({"messages": ["hi"]}))
        with pytest.raises(TrustLayerValidationError, match="AsyncTrustLayer"):
            inst.astream({"messages": ["hi"]})
        with pytest.raises(TrustLayerValidationError, match="AsyncTrustLayer"):
            inst.astream_events({"messages": ["hi"]})

        with pytest.raises(TrustLayerValidationError):
            instrument_graph(object(), client=client)
