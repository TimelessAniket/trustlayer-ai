"""Synchronous TrustLayer SDK usage example.

Required environment variables:
  TRUSTLAYER_PROJECT_ID  UUID of an existing TrustLayer project
  TRUSTLAYER_AGENT_ID    UUID of an agent belonging to that project

Optional environment variables:
  TRUSTLAYER_API_URL     TrustLayer backend base URL (default: http://localhost:8000)
  TRUSTLAYER_API_KEY     Scoped agent API key sent as X-API-Key
"""

from __future__ import annotations

import os
import sys
import uuid
from decimal import Decimal

from trustlayer import SpanType, ToolCallStatus, TrustLayer


def _get_required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"Missing required environment variable: {name}", file=sys.stderr)
        raise SystemExit(1)
    return value


def main() -> None:
    api_url = os.environ.get("TRUSTLAYER_API_URL", "http://localhost:8000")
    api_key = os.environ.get("TRUSTLAYER_API_KEY", "").strip() or None
    project_id = _get_required_env("TRUSTLAYER_PROJECT_ID")
    agent_id = _get_required_env("TRUSTLAYER_AGENT_ID")

    with TrustLayer(
        api_url=api_url,
        project_id=project_id,
        agent_id=agent_id,
        api_key=api_key,
        timeout=10.0,
        on_error="raise",
    ) as client:
        with client.trace(
            external_trace_id=f"sync-example-{uuid.uuid4().hex[:8]}",
            input_data={"query": "Where is my order?"},
        ) as trace:
            with trace.span("understand-question", span_type=SpanType.LLM) as llm_span:
                llm_span.set_input({"prompt": "Classify customer question"})
                llm_span.record_llm_call(
                    provider="openai",
                    model_name="gpt-4o-mini",
                    input_tokens=50,
                    output_tokens=20,
                    estimated_cost=Decimal("0.000050"),
                    latency_ms=180,
                    request_metadata={"temperature": 0.0},
                    response_metadata={"finish_reason": "stop"},
                )
                llm_span.set_output({"intent": "order_status"})

                with trace.span("lookup-order", span_type=SpanType.TOOL) as tool_span:
                    tool_span.record_tool_call(
                        tool_name="get_order_status",
                        arguments={"order_id": "ORD-42"},
                        result={"status": "in_transit"},
                        status=ToolCallStatus.COMPLETED,
                        latency_ms=45,
                    )

            trace.set_output({"answer": "Your order is on its way."})

    if trace.result is not None:
        print(f"Submitted trace {trace.result.id} ({trace.result.span_count} spans)")


if __name__ == "__main__":
    main()
