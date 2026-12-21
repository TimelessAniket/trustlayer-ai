import operator
import uuid
from typing import Annotated, TypedDict

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from trustlayer import MAX_SPANS_PER_TRACE, SDKConfig, SpanStatus, SpanType, TraceStatus

from trustlayer_langgraph import RedactionConfig, TrustLayerCallbackHandler


def _make_config() -> SDKConfig:
    return SDKConfig(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
    )


class SimpleState(TypedDict):
    x: str


class FanOutState(TypedDict):
    items: Annotated[list[str], operator.add]


def _assert_valid_span_tree(payload: dict) -> None:
    spans = payload["spans"]
    ids = [s["span_id"] for s in spans]
    assert len(ids) == len(set(ids)), "Duplicate span IDs detected"
    id_set = set(ids)
    roots = [s for s in spans if s["parent_span_id"] is None]
    assert len(roots) >= 1, "No root span found"
    for s in spans:
        uuid.UUID(s["span_id"])
        if s["parent_span_id"] is not None:
            uuid.UUID(s["parent_span_id"])
            assert s["parent_span_id"] in id_set, f"Orphan span: {s['name']}"
        assert s["end_time"] >= s["start_time"]
        assert s["latency_ms"] >= 0


def test_single_and_sequential_nodes() -> None:
    g = StateGraph(SimpleState)
    g.add_node("step_one", lambda s: {"x": s["x"] + " -> 1"})
    g.add_node("step_two", lambda s: {"x": s["x"] + " -> 2"})
    g.add_edge(START, "step_one")
    g.add_edge("step_one", "step_two")
    g.add_edge("step_two", END)
    app = g.compile()

    handler = TrustLayerCallbackHandler(_make_config())
    result = app.invoke({"x": "start"}, config={"callbacks": [handler]})
    assert result == {"x": "start -> 1 -> 2"}

    handler.finalize(output_data=result)
    payload = handler.build_payload()
    _assert_valid_span_tree(payload)

    assert payload["status"] == "completed"
    # Safe defaults: payloads disabled
    assert payload["input_data"] is None
    assert payload["output_data"] is None
    names = {s["name"] for s in payload["spans"]}
    assert {"LangGraph", "step_one", "step_two"}.issubset(names)
    root = next(s for s in payload["spans"] if s["parent_span_id"] is None)
    assert root["span_type"] == "agent"


def test_parallel_fan_out_and_conditional_graph() -> None:
    g = StateGraph(FanOutState)
    g.add_node("branch_a", lambda _s: {"items": ["a"]})
    g.add_node("branch_b", lambda _s: {"items": ["b"]})
    g.add_node("done", lambda _s: {"items": ["done"]})
    g.add_node("alt", lambda _s: {"items": ["alt"]})
    g.add_edge(START, "branch_a")
    g.add_edge(START, "branch_b")
    g.add_conditional_edges(
        "branch_a",
        lambda s: "done" if "a" in s["items"] else "alt",
        {"done": "done", "alt": "alt"},
    )
    g.add_edge("branch_b", END)
    g.add_edge("done", END)
    g.add_edge("alt", END)
    app = g.compile()

    handler = TrustLayerCallbackHandler(_make_config())
    result = app.invoke({"items": []}, config={"callbacks": [handler]})
    assert "a" in result["items"] and "b" in result["items"] and "done" in result["items"]

    handler.finalize(output_data=result)
    payload = handler.build_payload()
    _assert_valid_span_tree(payload)
    names = {s["name"] for s in payload["spans"]}
    assert {"branch_a", "branch_b", "done"}.issubset(names)
    assert "alt" not in names


def test_nested_subgraph_with_fake_model_and_tool() -> None:
    @tool
    def lookup_order(order_id: str) -> str:
        """Look up order status."""
        return f"shipped:{order_id}"

    fake_model = GenericFakeChatModel(messages=iter([AIMessage(content="Order shipped")]))

    sub = StateGraph(SimpleState)
    sub.add_node(
        "inner_tool_node",
        lambda s: {"x": lookup_order.invoke({"order_id": s["x"]})},
    )
    sub.add_edge(START, "inner_tool_node")
    sub.add_edge("inner_tool_node", END)
    subgraph = sub.compile()

    outer = StateGraph(SimpleState)
    outer.add_node("call_sub", subgraph)
    outer.add_node("respond", lambda s: {"x": fake_model.invoke(s["x"]).content})
    outer.add_edge(START, "call_sub")
    outer.add_edge("call_sub", "respond")
    outer.add_edge("respond", END)
    app = outer.compile()

    handler = TrustLayerCallbackHandler(
        _make_config(),
        redaction_config=RedactionConfig(
            capture_inputs=True,
            capture_outputs=True,
            capture_tool_arguments=True,
            capture_tool_results=True,
        ),
    )
    result = app.invoke({"x": "ORD-7"}, config={"callbacks": [handler]})
    assert result == {"x": "Order shipped"}

    handler.finalize(output_data=result)
    payload = handler.build_payload()
    _assert_valid_span_tree(payload)

    by_name = {s["name"]: s for s in payload["spans"]}
    assert "call_sub" in by_name
    assert "inner_tool_node" in by_name
    assert "lookup_order" in by_name
    assert by_name["lookup_order"]["span_type"] == "tool"
    assert by_name["lookup_order"]["input_data"] == {"order_id": "ORD-7"}
    assert by_name["lookup_order"]["output_data"] == {"value": "shipped:ORD-7"}

    llm_spans = [s for s in payload["spans"] if s["span_type"] == "llm"]
    assert len(llm_spans) == 1
    assert llm_spans[0]["parent_span_id"] == by_name["respond"]["span_id"]


def test_failed_node_and_failed_root_graph() -> None:
    def boom(_s: SimpleState) -> SimpleState:
        raise ValueError("node failure details")

    g = StateGraph(SimpleState)
    g.add_node("failing_node", boom)
    g.add_edge(START, "failing_node")
    g.add_edge("failing_node", END)
    app = g.compile()

    handler = TrustLayerCallbackHandler(_make_config())
    try:
        app.invoke({"x": "hi"}, config={"callbacks": [handler]})
    except ValueError as exc:
        handler.finalize(error=exc)
    else:
        raise AssertionError("Expected ValueError")

    payload = handler.build_payload()
    _assert_valid_span_tree(payload)
    assert payload["status"] == TraceStatus.FAILED.value
    assert payload["error_message"] == "ValueError: node failure details"
    failed_node = next(s for s in payload["spans"] if s["name"] == "failing_node")
    assert failed_node["status"] == SpanStatus.FAILED.value
    assert failed_node["metadata"]["error_type"] == "ValueError"
    assert failed_node["metadata"]["error_message"] == "node failure details"


def test_duplicate_events_internal_filtering_and_non_uuid_run_ids() -> None:
    handler = TrustLayerCallbackHandler(_make_config(), capture_internal_chains=False)
    root_id = "not-a-uuid-root"
    internal_id = "not-a-uuid-internal"
    tool_id = "not-a-uuid-tool"
    llm_id = "not-a-uuid-llm"

    handler.on_chain_start(None, {"x": "1"}, run_id=root_id, parent_run_id=None, name="Root")  # type: ignore[arg-type]
    # Duplicate root start ignored
    handler.on_chain_start(None, {"x": "1"}, run_id=root_id, parent_run_id=None, name="RootDup")  # type: ignore[arg-type]
    # Internal chain skipped (no langgraph_node metadata)
    handler.on_chain_start(
        {"name": "InternalRunnable"},
        {"x": "1"},
        run_id=internal_id,
        parent_run_id=root_id,  # type: ignore[arg-type]
    )
    # Tool under skipped internal chain must re-attach to Root (no orphan!)
    handler.on_tool_start(
        {"name": "calc"},
        '{"a": 1}',
        run_id=tool_id,
        parent_run_id=internal_id,  # type: ignore[arg-type]
    )
    handler.on_tool_end({"sum": 2}, run_id=tool_id)  # type: ignore[arg-type]
    # Duplicate tool end ignored safely
    handler.on_tool_end({"sum": 999}, run_id=tool_id)  # type: ignore[arg-type]
    # Overlapping on_chat_model_start + on_llm_start for same run_id creates only 1 span
    handler.on_chat_model_start(
        {"name": "FakeChat"},
        [[]],
        run_id=llm_id,
        parent_run_id=root_id,  # type: ignore[arg-type]
    )
    handler.on_llm_start(
        {"name": "FakeLLM"},
        ["prompt"],
        run_id=llm_id,
        parent_run_id=root_id,  # type: ignore[arg-type]
    )
    handler.on_llm_error(RuntimeError("llm boom"), run_id=llm_id)  # type: ignore[arg-type]
    handler.on_chain_end({"x": "done"}, run_id=internal_id)  # type: ignore[arg-type]
    handler.on_chain_end({"x": "done"}, run_id=root_id)  # type: ignore[arg-type]

    handler.finalize()
    payload = handler.build_payload()
    _assert_valid_span_tree(payload)

    names = [s["name"] for s in payload["spans"]]
    assert names == ["Root", "calc", "FakeChat"]
    root_span, tool_span, llm_span = payload["spans"]
    assert tool_span["parent_span_id"] == root_span["span_id"]
    assert llm_span["span_type"] == SpanType.LLM.value
    assert llm_span["status"] == SpanStatus.FAILED.value


def test_internal_chains_captured_when_enabled() -> None:
    handler = TrustLayerCallbackHandler(_make_config(), capture_internal_chains=True)
    root_id, inner_id = uuid.uuid4(), uuid.uuid4()
    handler.on_chain_start(None, {}, run_id=root_id, name="Root")  # type: ignore[arg-type]
    handler.on_chain_start(
        {"name": "HelperChain"},
        {},
        run_id=inner_id,
        parent_run_id=root_id,
    )
    handler.on_chain_end({}, run_id=inner_id)
    handler.on_chain_end({}, run_id=root_id)
    handler.finalize()
    payload = handler.build_payload()
    assert [s["name"] for s in payload["spans"]] == ["Root", "HelperChain"]


def test_span_cap_prevents_exceeding_max_spans() -> None:
    handler = TrustLayerCallbackHandler(_make_config())
    root_id = uuid.uuid4()
    handler.on_chain_start(None, {}, run_id=root_id, name="Root")  # type: ignore[arg-type]
    for i in range(MAX_SPANS_PER_TRACE + 10):
        nid = uuid.uuid4()
        handler.on_chain_start(
            None,  # type: ignore[arg-type]
            {},
            run_id=nid,
            parent_run_id=root_id,
            metadata={"langgraph_node": f"node_{i}"},
        )
        handler.on_chain_end({}, run_id=nid)
    handler.on_chain_end({}, run_id=root_id)
    handler.finalize()
    payload = handler.build_payload()
    assert len(payload["spans"]) == MAX_SPANS_PER_TRACE
