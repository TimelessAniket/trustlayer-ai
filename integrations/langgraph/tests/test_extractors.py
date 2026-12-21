import json
import math
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from trustlayer_langgraph import (
    UNKNOWN_VALUE,
    extract_llm_metadata,
    extract_model_name,
    extract_provider_name,
    extract_request_metadata,
    extract_response_metadata,
    extract_token_usage,
    normalize_tool_input,
    normalize_tool_output,
    to_json_safe,
    validate_estimated_cost,
)


def test_normalize_tool_input_variants() -> None:
    assert normalize_tool_input({"order_id": "ORD-1"}) == {"order_id": "ORD-1"}
    assert normalize_tool_input('{"order_id": "ORD-2", "count": 2}') == {
        "order_id": "ORD-2",
        "count": 2,
    }
    assert normalize_tool_input("{invalid json") == {"input": "{invalid json"}
    assert normalize_tool_input("plain text") == {"input": "plain text"}
    assert normalize_tool_input("[1, 2, 3]") == {"input": [1, 2, 3]}
    assert normalize_tool_input(42) == {"input": 42}
    assert normalize_tool_input(True) == {"input": True}
    assert normalize_tool_input(["a", "b"]) == {"input": ["a", "b"]}
    assert normalize_tool_input(None) == {}


def test_normalize_tool_output_variants() -> None:
    assert normalize_tool_output(None) is None
    assert normalize_tool_output({"ok": True}) == {"ok": True}
    assert normalize_tool_output("done") == {"value": "done"}
    assert normalize_tool_output([1, 2]) == {"value": [1, 2]}
    assert normalize_tool_output(123) == {"value": 123}

    msg = ToolMessage(content="shipped", tool_call_id="tc-1", name="get_order")
    assert normalize_tool_output(msg) == {
        "type": "tool",
        "content": "shipped",
        "name": "get_order",
    }


def test_json_safe_conversion_types_and_unsupported_objects() -> None:
    uid = uuid.uuid4()
    ts = datetime(2026, 12, 20, 10, 30, tzinfo=UTC)
    naive = datetime(2026, 12, 20, 10, 30)

    class CustomSecretObj:
        def __repr__(self) -> str:
            return "SECRET_REPR_DO_NOT_LEAK"

    converted = to_json_safe(
        {
            "uuid": uid,
            "dt": ts,
            "naive": naive,
            "cost": Decimal("0.000125"),
            "nan": math.nan,
            "tuple": (1, 2),
            "msg": HumanMessage(content="hello"),
            "unsupported": CustomSecretObj(),
        }
    )

    assert converted["uuid"] == str(uid)
    assert converted["dt"] == "2026-12-20T10:30:00Z"
    assert converted["naive"] == "2026-12-20T10:30:00"
    assert converted["cost"] == "0.000125"
    assert converted["nan"] is None
    assert converted["tuple"] == [1, 2]
    assert converted["msg"] == {"type": "human", "content": "hello"}
    assert converted["unsupported"] == {"_unserializable_type": "CustomSecretObj"}
    assert "SECRET_REPR_DO_NOT_LEAK" not in json.dumps(converted)

    # Circular reference handled safely
    cyc: dict = {}
    cyc["self"] = cyc
    assert to_json_safe(cyc) == {"self": "[CIRCULAR]"}


def test_provider_and_model_extraction_fallbacks() -> None:
    assert extract_provider_name() == UNKNOWN_VALUE
    assert extract_model_name() == UNKNOWN_VALUE

    assert (
        extract_provider_name(metadata={"ls_provider": "openai"})
        == "openai"
    )
    assert (
        extract_provider_name(invocation_params={"_type": "anthropic-chat"})
        == "anthropic-chat"
    )

    assert extract_model_name(metadata={"ls_model_name": "gpt-4o-mini"}) == "gpt-4o-mini"
    assert (
        extract_model_name(invocation_params={"model": "claude-3-5-sonnet"})
        == "claude-3-5-sonnet"
    )
    assert extract_model_name(llm_output={"model_name": "gemini-2.0-flash"}) == "gemini-2.0-flash"


def test_token_usage_extraction_and_missing_values() -> None:
    # Missing usage returns None fields rather than inventing 0s
    assert extract_token_usage() == {
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
    }

    # Prefers AIMessage.usage_metadata
    ai_msg = AIMessage(
        content="hi",
        usage_metadata={"input_tokens": 80, "output_tokens": 20, "total_tokens": 100},
    )
    fake_response = SimpleNamespace(
        generations=[[SimpleNamespace(message=ai_msg)]],
        llm_output={"token_usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
    )
    assert extract_token_usage(response=fake_response) == {
        "input_tokens": 80,
        "output_tokens": 20,
        "total_tokens": 100,
    }

    # Falls back to llm_output.token_usage and computes missing total
    assert extract_token_usage(
        llm_output={"token_usage": {"prompt_tokens": 40, "completion_tokens": 15}}
    ) == {
        "input_tokens": 40,
        "output_tokens": 15,
        "total_tokens": 55,
    }


def test_estimated_cost_validation() -> None:
    assert validate_estimated_cost(None) is None
    assert validate_estimated_cost(Decimal("0.000185")) == Decimal("0.000185")
    assert validate_estimated_cost(Decimal("0")) == Decimal("0")
    assert validate_estimated_cost(Decimal("999999.999999")) == Decimal("999999.999999")
    assert validate_estimated_cost(Decimal("-0.01")) is None
    assert validate_estimated_cost(Decimal("0.1234567")) is None
    assert validate_estimated_cost(Decimal("1000000")) is None
    assert validate_estimated_cost(Decimal("NaN")) is None
    assert validate_estimated_cost(0.001) is None


def test_request_response_and_combined_llm_metadata() -> None:
    req = extract_request_metadata(
        invocation_params={
            "temperature": 0.2,
            "api_key": "DO_NOT_COPY",
            "headers": {"Authorization": "Bearer secret"},
        },
        metadata={"ls_provider": "openai", "ls_model_name": "gpt-4o-mini"},
    )
    assert req == {
        "temperature": 0.2,
        "ls_provider": "openai",
        "ls_model_name": "gpt-4o-mini",
    }

    ai_msg = AIMessage(
        content="answer",
        usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        response_metadata={"finish_reason": "stop", "raw_debug": "skip"},
    )
    response = SimpleNamespace(
        generations=[[SimpleNamespace(message=ai_msg)]],
        llm_output={"model_name": "gpt-4o-mini"},
    )
    resp_meta = extract_response_metadata(response=response)
    assert resp_meta == {"finish_reason": "stop", "model_name": "gpt-4o-mini"}

    combined = extract_llm_metadata(
        metadata={"ls_provider": "openai", "ls_model_name": "gpt-4o-mini"},
        invocation_params={"temperature": 0.2},
        response=response,
        estimated_cost=Decimal("0.000010"),
    )
    assert combined.provider == "openai"
    assert combined.model_name == "gpt-4o-mini"
    assert combined.total_tokens == 15
    assert combined.estimated_cost == Decimal("0.000010")
