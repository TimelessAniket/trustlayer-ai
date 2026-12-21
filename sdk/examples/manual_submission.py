"""Manual trace submission and discard example using the TrustLayer SDK.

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
        # 1. Manual lifecycle: start_trace -> finish() -> submit()
        trace = client.start_trace(
            external_trace_id=f"manual-submit-{uuid.uuid4().hex[:8]}",
            input_data={"task": "manual demo"},
        )
        with trace.span("lookup", span_type=SpanType.TOOL) as span:
            span.record_tool_call(
                tool_name="health_check",
                arguments={"target": "local"},
                result={"ok": True},
                status=ToolCallStatus.COMPLETED,
                latency_ms=12,
            )
        trace.set_output({"completed": True})
        trace.finish()
        receipt = trace.submit()
        if receipt is not None:
            print(f"Manually submitted trace {receipt.id}")

        # 2. Discard a trace so it is never sent (even with auto_submit=True)
        with client.trace(
            external_trace_id=f"discard-demo-{uuid.uuid4().hex[:8]}",
            auto_submit=True,
        ) as discarded:
            with discarded.span("scratch-step", span_type=SpanType.CUSTOM):
                pass
            discarded.discard()
        print(f"Discarded trace submitted={discarded.is_submitted}")


if __name__ == "__main__":
    main()
