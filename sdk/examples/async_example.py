"""Asynchronous TrustLayer SDK usage example.

Required environment variables:
  TRUSTLAYER_PROJECT_ID  UUID of an existing TrustLayer project
  TRUSTLAYER_AGENT_ID    UUID of an agent belonging to that project

Optional environment variables:
  TRUSTLAYER_API_URL     TrustLayer backend base URL (default: http://localhost:8000)
  TRUSTLAYER_API_KEY     Scoped agent API key sent as X-API-Key
"""

from __future__ import annotations

import asyncio
import os
import sys
import uuid
from decimal import Decimal

from trustlayer import AsyncTrustLayer, SpanType, ToolCallStatus


def _get_required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"Missing required environment variable: {name}", file=sys.stderr)
        raise SystemExit(1)
    return value


async def main() -> None:
    api_url = os.environ.get("TRUSTLAYER_API_URL", "http://localhost:8000")
    api_key = os.environ.get("TRUSTLAYER_API_KEY", "").strip() or None
    project_id = _get_required_env("TRUSTLAYER_PROJECT_ID")
    agent_id = _get_required_env("TRUSTLAYER_AGENT_ID")

    async with AsyncTrustLayer(
        api_url=api_url,
        project_id=project_id,
        agent_id=agent_id,
        api_key=api_key,
        timeout=10.0,
        on_error="raise",
    ) as client:
        async with client.trace(
            external_trace_id=f"async-example-{uuid.uuid4().hex[:8]}",
            input_data={"query": "Check account status"},
        ) as trace:
            async with trace.span("agent-processing", span_type=SpanType.AGENT) as root:
                root.set_input({"query": "Check account status"})
                async with trace.span("llm-step", span_type=SpanType.LLM) as llm_span:
                    llm_span.record_llm_call(
                        provider="openai",
                        model_name="gpt-4o-mini",
                        input_tokens=40,
                        output_tokens=15,
                        estimated_cost=Decimal("0.000045"),
                        latency_ms=110,
                    )
                    async with trace.span("tool-step", span_type=SpanType.TOOL) as tool_span:
                        tool_span.record_tool_call(
                            tool_name="fetch_account",
                            arguments={"account_id": "ACC-1"},
                            result={"status": "active"},
                            status=ToolCallStatus.COMPLETED,
                            latency_ms=35,
                        )
                root.set_output({"ok": True})
            trace.set_output({"answer": "Your account is active."})

    if trace.result is not None:
        print(f"Submitted async trace {trace.result.id} ({trace.result.span_count} spans)")


if __name__ == "__main__":
    asyncio.run(main())
