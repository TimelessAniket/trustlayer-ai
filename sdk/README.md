# TrustLayer Python SDK

Standalone, framework-independent Python SDK for **TrustLayer AI — Agent Evaluation, Observability & Governance Platform**.

The SDK lets developers instrument any Python AI agent (custom loops, tool-calling pipelines, or any orchestration framework) and submit complete execution traces atomically to the TrustLayer ingestion API (`POST /api/v1/traces`).

## Why Standalone?

- **Python 3.11+**
- **Minimal runtime dependency:** `httpx>=0.27.0,<1.0.0` only
- **Framework-independent:** zero dependency on FastAPI, SQLAlchemy, Pydantic, PostgreSQL, Redis, Celery, or LangGraph
- **Backend separation:** communicates strictly over HTTP with the TrustLayer backend API; never imports backend modules

## Installation

### Local Development (from repository root)

```powershell
pip install -e ./sdk
```

With dev tools (`pytest`, `ruff`):

```powershell
pip install -e "./sdk[dev]"
```

### Future Published Package

> Not yet published to PyPI.

```text
pip install trustlayer
```

## Configuration

`TrustLayer`, `AsyncTrustLayer`, and `SDKConfig` accept the same configuration parameters:

| Parameter | Type | Default | Description |
|---|---|---|---|
| `api_url` | `str` | *(required)* | Base HTTP or HTTPS URL of the TrustLayer backend (trailing slashes are stripped; query strings/fragments are rejected). |
| `project_id` | `str` | *(required)* | Valid UUID string identifying the target project. |
| `agent_id` | `str` | *(required)* | Valid UUID string identifying the registered agent (must belong to `project_id`). |
| `timeout` | `float` | `10.0` | Finite HTTP request timeout in seconds (`> 0`). |
| `on_error` | `"raise" \| "log" \| "ignore"` | `"log"` | Behavior when trace submission fails during `submit()`, `asubmit()`, or context exit. |
| `api_key` | `str \| None` | `None` | Optional scoped agent API key sent as the `X-API-Key` header (never placed in URLs, `repr()`, logs, or exception messages). Required by the backend for `POST /api/v1/traces`. |

### Error Policies (`on_error`)

- **`"log"`** *(default)*: logs a safe warning (external trace ID, error class, HTTP status code — never payloads or credentials) and lets the host agent continue.
- **`"raise"`**: propagates `TrustLayerError` subclasses to the caller on normal completion or manual submission. When an original agent exception is already propagating out of a trace context, the SDK **always preserves the original agent exception** and logs the submission failure safely instead of masking it.
- **`"ignore"`**: silently suppresses submission errors (`trace.is_submitted` remains `False`, `trace.result` remains `None`).

## Synchronous Usage

```python
import os
from decimal import Decimal

from trustlayer import SpanType, ToolCallStatus, TrustLayer

with TrustLayer(
    api_url="http://localhost:8000",
    project_id="11111111-1111-1111-1111-111111111111",
    agent_id="22222222-2222-2222-2222-222222222222",
    api_key=os.environ.get("TRUSTLAYER_API_KEY"),  # sent as X-API-Key header
    timeout=10.0,
    on_error="log",
) as client:
    with client.trace(
        external_trace_id="support-run-001",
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

    # Returned on successful HTTP 201 ingestion:
    receipt = trace.result
    if receipt is not None:
        print(receipt.id, receipt.span_count, receipt.span_id_map)
```

`trace.record_llm_call(...)` and `trace.record_tool_call(...)` are also available as convenience methods that attach to the currently active span in the trace (raising `TrustLayerStateError` if no span is active).

## Asynchronous Usage

```python
import asyncio
from decimal import Decimal

from trustlayer import AsyncTrustLayer, SpanType, ToolCallStatus


async def main() -> None:
    async with AsyncTrustLayer(
        api_url="http://localhost:8000",
        project_id="11111111-1111-1111-1111-111111111111",
        agent_id="22222222-2222-2222-2222-222222222222",
        timeout=10.0,
        on_error="log",
    ) as client:
        async with client.trace(
            external_trace_id="async-run-001",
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
            print(trace.result.id, trace.result.span_count)


asyncio.run(main())
```

Nested span tracking uses Python `contextvars` with an immutable tuple stack, so concurrent `asyncio` tasks and threads remain completely isolated.

## Manual Submission & Discard

Use `auto_submit=False` (or `client.start_trace(...)`) when you want explicit control over submitting or discarding a trace:

- **`trace.finish(status=..., error=..., output_data=...)`**: finalizes timestamps and latency. Rejects finishing with open spans on normal completion (`TrustLayerStateError`).
- **`trace.submit()`**: synchronous submission for traces created with `TrustLayer`. Requires the trace to be finished, not discarded, and not already submitted. Calling `submit()` on an `AsyncTrustLayer` trace raises `TrustLayerStateError`.
- **`await trace.asubmit()`**: asynchronous submission for traces created with `AsyncTrustLayer`. Calling `asubmit()` on a synchronous `TrustLayer` trace raises `TrustLayerStateError`.
- **`trace.discard()`**: cancels submission (even if `auto_submit=True`), releases any open span context tokens in LIFO order, and clears buffered records. Cannot be called after a trace has already been submitted.

```python
trace = client.start_trace(external_trace_id="manual-run-001")
with trace.span("step-1", span_type=SpanType.CHAIN):
    ...
trace.finish()
receipt = trace.submit()  # or: trace.discard()
```

## Error Handling

All SDK exceptions inherit from `TrustLayerError`:

| Exception | When Raised |
|---|---|
| `TrustLayerValidationError` | Invalid `SDKConfig`, record values (e.g., naive datetimes, negative tokens/costs, float `estimated_cost`, non-dict JSON payloads), duplicate/orphan/cyclic spans, invalid LLM/tool references, or exceeded limits (`500` spans/LLM/tool calls, depth `64`). |
| `TrustLayerStateError` | Invalid lifecycle state (open spans on finish/submit, unfinished trace on submit, double submission, submission/mutation after discard, wrong sync/async submit method, closed client/transport, or no active span for trace-level recorders). |
| `TrustLayerTransportError` | HTTP timeout or connection/network failure. |
| `TrustLayerAPIError` | Non-2xx HTTP response (exposes `.status_code`, `.code`, and sanitized `.detail`) or invalid receipt response body. For HTTP `422`, raw submitted `input` values are stripped from error summaries. |
| `TrustLayerConflictError` | Subclass of `TrustLayerAPIError` for HTTP `409 Conflict` (e.g., duplicate `(agent_id, external_trace_id)`). Never silently overwrites existing traces. |

## Payload Limits & Formatting Rules

- All timestamps must be **timezone-aware** `datetime` instances (serialized as UTC ISO 8601 strings ending in `Z`).
- `input_data`, `output_data`, `metadata`, `request_metadata`, `response_metadata`, `arguments`, and `result` must be Python `dict` objects (or `None` where optional).
- `estimated_cost` must be a finite, non-negative `Decimal` fitting `NUMERIC(12, 6)` (serialized as a fixed-point string without floating-point rounding).
- `total_tokens` defaults to `input_tokens + output_tokens` when omitted; if supplied, it must be `>= input_tokens + output_tokens`.
- Client-side limits match the ingestion API: `MAX_SPANS_PER_TRACE = 500`, `MAX_LLM_CALLS_PER_TRACE = 500`, `MAX_TOOL_CALLS_PER_TRACE = 500`, `MAX_SPAN_DEPTH = 64`.

## Data Privacy

- The SDK **logs only**: `external_trace_id`, error class name, and HTTP status code when reporting submission failures under `on_error="log"` (or while preserving an original agent exception).
- The SDK **never logs**: request bodies, prompts, responses, tool arguments/results, metadata dicts, headers, or credentials.
- **Developer responsibility:** do not place passwords, API keys, access tokens, secrets, or sensitive personal data into `input_data`, `output_data`, `metadata`, `arguments`, `result`, `request_metadata`, or `response_metadata`.

## Examples

Runnable example scripts live under `sdk/examples/`:

- `sdk/examples/sync_example.py`
- `sdk/examples/async_example.py`
- `sdk/examples/manual_submission.py`

Set environment variables before running against a local TrustLayer backend:

```powershell
$env:TRUSTLAYER_API_URL = "http://localhost:8000"
$env:TRUSTLAYER_PROJECT_ID = "<your-project-uuid>"
$env:TRUSTLAYER_AGENT_ID = "<your-agent-uuid>"
python sdk/examples/sync_example.py
```

## Public API Reference

Top-level exports from `trustlayer`:

- **Clients & Transports:** `TrustLayer`, `AsyncTrustLayer`, `HTTPTransport`, `AsyncHTTPTransport`
- **Configuration:** `SDKConfig`, `ErrorPolicy`
- **Lifecycle:** `TraceContext`, `SpanContext`
- **Models & Enums:** `TraceRecord`, `SpanRecord`, `LLMCallRecord`, `ToolCallRecord`, `IngestionReceipt`, `TraceStatus`, `SpanType`, `SpanStatus`, `ToolCallStatus`
- **Serialization & Limits:** `serialize_trace`, `MAX_SPANS_PER_TRACE`, `MAX_LLM_CALLS_PER_TRACE`, `MAX_TOOL_CALLS_PER_TRACE`, `MAX_SPAN_DEPTH`
- **Exceptions:** `TrustLayerError`, `TrustLayerValidationError`, `TrustLayerStateError`, `TrustLayerTransportError`, `TrustLayerAPIError`, `TrustLayerConflictError`

## Limitations

- Scoped agent API-key auth is supported via `api_key=...` (`X-API-Key` header). Create keys via `POST /api/v1/projects/{project_id}/agents/{agent_id}/api-keys`. Store keys in environment variables (e.g. `TRUSTLAYER_API_KEY`) — never hardcode or commit them.
- LangGraph support is provided separately via the optional `trustlayer-langgraph` package in `integrations/langgraph/` (not bundled in the core SDK).
- Batch or streaming span ingestion is **not** supported; traces are buffered in memory and submitted once upon completion.
- Both synchronous (`TrustLayer`) and asynchronous (`AsyncTrustLayer`) clients are implemented.
- The TrustLayer backend must be running and reachable to persist traces.
- Not yet published to PyPI.

## Development & Testing

```powershell
pytest -c sdk/pyproject.toml sdk/tests -v
ruff check --config sdk/pyproject.toml sdk
```
