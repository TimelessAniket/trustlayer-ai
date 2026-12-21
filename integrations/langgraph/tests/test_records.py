import sys
import uuid
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from trustlayer import SDKConfig, SpanStatus, ToolCallStatus

from trustlayer_langgraph import RedactionConfig, TrustLayerCallbackHandler


def _make_config() -> SDKConfig:
    return SDKConfig(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
    )


def test_chat_model_and_llm_records_with_dedup_and_usage() -> None:
    handler = TrustLayerCallbackHandler(_make_config())
    root_id, chat_id, llm_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    handler.on_chain_start(None, {}, run_id=root_id, name="LangGraph")  # type: ignore[arg-type]

    # Chat model start + overlapping on_llm_start for same run_id -> 1 span, 1 LLMCallRecord
    handler.on_chat_model_start(
        {"name": "ChatFake"},
        [[]],
        run_id=chat_id,
        parent_run_id=root_id,
        metadata={"ls_provider": "openai", "ls_model_name": "gpt-4o-mini"},
        invocation_params={"temperature": 0.2, "api_key": "DO_NOT_RECORD"},
    )
    handler.on_llm_start(
        {"name": "ChatFakeDup"},
        ["ignored"],
        run_id=chat_id,
        parent_run_id=root_id,
    )
    ai_msg = AIMessage(
        content="ok",
        usage_metadata={"input_tokens": 60, "output_tokens": 15, "total_tokens": 75},
        response_metadata={"finish_reason": "stop"},
    )
    chat_resp = SimpleNamespace(
        generations=[[SimpleNamespace(message=ai_msg)]],
        llm_output={"model_name": "gpt-4o-mini"},
    )
    handler.on_llm_end(
        chat_resp,
        run_id=chat_id,
        parent_run_id=root_id,
        estimated_cost=Decimal("0.000120"),
    )
    # Duplicate on_llm_end must NOT duplicate record
    handler.on_llm_end(chat_resp, run_id=chat_id, parent_run_id=root_id)

    # Plain LLM call with missing usage & invalid float cost -> usage_reported=False, cost=None
    handler.on_llm_start(
        {"name": "PlainLLM"},
        ["hello"],
        run_id=llm_id,
        parent_run_id=root_id,
    )
    handler.on_llm_end(
        SimpleNamespace(generations=[], llm_output=None),
        run_id=llm_id,
        parent_run_id=root_id,
        estimated_cost=0.123,
    )

    handler.on_chain_end({}, run_id=root_id)
    handler.finalize()
    payload = handler.build_payload()

    assert len(payload["llm_calls"]) == 2
    span_ids = {s["span_id"] for s in payload["spans"]}
    llm_by_span = {c["span_id"]: c for c in payload["llm_calls"]}
    assert set(llm_by_span.keys()).issubset(span_ids)

    c1 = llm_by_span[str(chat_id)]
    assert c1["provider"] == "openai"
    assert c1["model_name"] == "gpt-4o-mini"
    assert c1["input_tokens"] == 60
    assert c1["output_tokens"] == 15
    assert c1["total_tokens"] == 75
    assert c1["estimated_cost"] == "0.000120"
    assert c1["request_metadata"] == {
        "temperature": 0.2,
        "ls_provider": "openai",
        "ls_model_name": "gpt-4o-mini",
    }
    assert "api_key" not in c1["request_metadata"]
    assert c1["response_metadata"]["usage_reported"] is True
    assert c1["response_metadata"]["finish_reason"] == "stop"

    c2 = llm_by_span[str(llm_id)]
    assert c2["provider"] == "unknown"
    assert c2["model_name"] == "unknown"
    assert c2["input_tokens"] == 0
    assert c2["output_tokens"] == 0
    assert c2["total_tokens"] == 0
    assert c2["estimated_cost"] is None
    assert c2["response_metadata"]["usage_reported"] is False


def test_failed_llm_call_records_span_and_llm_record() -> None:
    handler = TrustLayerCallbackHandler(_make_config())
    root_id, llm_id = uuid.uuid4(), uuid.uuid4()
    handler.on_chain_start(None, {}, run_id=root_id, name="LangGraph")  # type: ignore[arg-type]
    handler.on_chat_model_start(
        {"name": "FailingChat"},
        [[]],
        run_id=llm_id,
        parent_run_id=root_id,
        metadata={"ls_provider": "anthropic", "ls_model_name": "claude-test"},
    )
    handler.on_llm_error(RuntimeError("rate limited"), run_id=llm_id, parent_run_id=root_id)
    handler.on_chain_end({}, run_id=root_id)
    handler.finalize()

    payload = handler.build_payload()
    assert len(payload["llm_calls"]) == 1
    llm_call = payload["llm_calls"][0]
    assert llm_call["provider"] == "anthropic"
    assert llm_call["model_name"] == "claude-test"
    assert llm_call["response_metadata"]["status"] == "failed"
    assert llm_call["response_metadata"]["error_type"] == "RuntimeError"
    llm_span = next(s for s in payload["spans"] if s["span_id"] == llm_call["span_id"])
    assert llm_span["status"] == SpanStatus.FAILED.value


def test_tool_call_records_normalization_redaction_and_failure() -> None:
    handler = TrustLayerCallbackHandler(
        _make_config(),
        redaction_config=RedactionConfig(
            capture_tool_arguments=True,
            capture_tool_results=True,
        ),
    )
    root_id, t1, t2, t3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    handler.on_chain_start(None, {}, run_id=root_id, name="LangGraph")  # type: ignore[arg-type]

    # Dict arguments + primitive result + secret redaction
    handler.on_tool_start(
        {"name": "search_kb"},
        "",
        run_id=t1,
        parent_run_id=root_id,
        inputs={"query": "refund", "api_key": "SECRET_KEY"},
    )
    handler.on_tool_end("found 3 articles", run_id=t1)

    # JSON string arguments + ToolMessage output
    handler.on_tool_start(
        {"name": "get_order"},
        '{"order_id": "ORD-1"}',
        run_id=t2,
        parent_run_id=root_id,
    )
    handler.on_tool_end(
        ToolMessage(content="shipped", tool_call_id="c1", name="get_order"),
        run_id=t2,
    )

    # Failed tool call
    handler.on_tool_start(
        {"name": "broken_tool"},
        "plain string arg",
        run_id=t3,
        parent_run_id=root_id,
    )
    handler.on_tool_error(ValueError("timeout calling vendor"), run_id=t3)

    handler.on_chain_end({}, run_id=root_id)
    handler.finalize()
    payload = handler.build_payload()

    assert len(payload["tool_calls"]) == 3
    by_name = {tc["tool_name"]: tc for tc in payload["tool_calls"]}
    assert by_name["search_kb"]["arguments"] == {"query": "refund", "api_key": "[REDACTED]"}
    assert by_name["search_kb"]["result"] == {"value": "found 3 articles"}
    assert by_name["search_kb"]["status"] == ToolCallStatus.COMPLETED.value

    assert by_name["get_order"]["arguments"] == {"order_id": "ORD-1"}
    assert by_name["get_order"]["result"] == {
        "type": "tool",
        "content": "shipped",
        "name": "get_order",
    }

    assert by_name["broken_tool"]["arguments"] == {"input": "plain string arg"}
    assert by_name["broken_tool"]["result"] is None
    assert by_name["broken_tool"]["status"] == ToolCallStatus.FAILED.value
    assert by_name["broken_tool"]["error_message"] == "timeout calling vendor"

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
        assert len(parsed.tool_calls) == 3


def test_tool_privacy_defaults_omit_arguments_and_results() -> None:
    handler = TrustLayerCallbackHandler(_make_config())
    root_id, tool_id = uuid.uuid4(), uuid.uuid4()
    handler.on_chain_start(None, {}, run_id=root_id, name="LangGraph")  # type: ignore[arg-type]
    handler.on_tool_start(
        {"name": "secret_tool"},
        "",
        run_id=tool_id,
        parent_run_id=root_id,
        inputs={"password": "never-capture"},
    )
    handler.on_tool_end({"token": "never-capture"}, run_id=tool_id)
    handler.on_chain_end({}, run_id=root_id)
    handler.finalize()

    tc = handler.build_payload()["tool_calls"][0]
    assert tc["arguments"] == {}
    assert tc["result"] is None
