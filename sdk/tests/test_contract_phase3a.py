"""Optional contract test validating SDK serializer output against Phase 3A backend schema."""

import sys
import uuid
from decimal import Decimal
from pathlib import Path

import pytest

from trustlayer import SDKConfig, SpanType, ToolCallStatus, TraceContext


def test_serialized_payload_validates_against_phase_3a_backend_schema() -> None:
    backend_dir = Path(__file__).resolve().parents[2] / "backend"
    if not backend_dir.exists():
        pytest.skip("Backend directory not present in standalone SDK environment.")

    sys.path.insert(0, str(backend_dir))
    try:
        pydantic_schema = pytest.importorskip("app.schemas.trace_ingestion")
    finally:
        if str(backend_dir) in sys.path:
            sys.path.remove(str(backend_dir))

    cfg = SDKConfig(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
    )
    with TraceContext(cfg, external_trace_id="contract-001") as trace:
        trace.set_input({"query": "Check invoice"})
        with trace.span("agent-root", SpanType.AGENT, metadata={"framework": "custom"}) as root:
            root.set_input({"step": "start"})
            with trace.span("llm-plan", SpanType.LLM) as llm_span:
                llm_span.record_llm_call(
                    provider="openai",
                    model_name="gpt-4o-mini",
                    input_tokens=80,
                    output_tokens=20,
                    estimated_cost=Decimal("0.000120"),
                    latency_ms=150,
                    request_metadata={"temperature": 0.2},
                    response_metadata={"finish_reason": "tool_calls"},
                )
                with trace.span("tool-exec", SpanType.TOOL) as tool_span:
                    tool_span.record_tool_call(
                        tool_name="fetch_invoice",
                        arguments={"invoice_id": "INV-1"},
                        result={"status": "paid"},
                        status=ToolCallStatus.COMPLETED,
                        latency_ms=45,
                    )
            root.set_output({"done": True})
        trace.set_output({"answer": "Invoice INV-1 is paid."})

    payload = trace.to_payload()
    parsed = pydantic_schema.TraceIngestRequest.model_validate(payload)

    assert str(parsed.project_id) == cfg.project_id
    assert str(parsed.agent_id) == cfg.agent_id
    assert parsed.external_trace_id == "contract-001"
    assert len(parsed.spans) == 3
    assert len(parsed.llm_calls) == 1
    assert parsed.llm_calls[0].total_tokens == 100
    assert parsed.llm_calls[0].estimated_cost == Decimal("0.000120")
    assert len(parsed.tool_calls) == 1
