# TrustLayer LangGraph Integration (`trustlayer-langgraph`)

Optional LangGraph integration package for **TrustLayer AI — Agent Evaluation, Observability & Governance Platform**.

> **Status:** Phase 3C.5 — Feature-complete for local integration use (`invoke()`, `ainvoke()`, `stream()`, `astream()`, and `astream_events(version="v2")`). Neither `trustlayer` nor `trustlayer-langgraph` has been published to PyPI yet, and this integration is not yet production-certified against live third-party LLM provider SDKs.

## Why a Separate Package?

The core `trustlayer` SDK (`sdk/`) stays framework-independent with only `httpx` as a runtime dependency. Users who do not use LangGraph never have to install `langgraph` or `langchain-core`.

## Architecture & Module Responsibilities

```text
integrations/langgraph/src/trustlayer_langgraph/
├── __init__.py        # Public API exports and package version
├── callback.py        # Thread-safe sync callback handler (spans, LLM & tool records, limits)
├── async_callback.py  # Async callback handler delegating state to TrustLayerCallbackHandler
├── wrapper.py         # InstrumentedGraph & instrument_graph() for invoke/ainvoke/streaming
├── extractors.py      # Defensive JSON-safe normalization & LLM metadata extractors
└── redaction.py       # Non-mutating RedactionConfig, key redaction, & capture policies
```

Data flows from LangGraph callbacks → `TrustLayerCallbackHandler` / `AsyncTrustLayerCallbackHandler` → core SDK `serialize_trace()` → `HTTPTransport` / `AsyncHTTPTransport` → `POST /api/v1/traces`. No backend modules or private SDK attributes (`_transport`) are accessed.

## Compatibility Baseline

Verified against the repository's existing environment:
- Python `>=3.11`
- `trustlayer>=0.1.0,<0.2.0` (local monorepo package in `sdk/`)
- `langgraph>=0.6.0,<0.7.0` (tested baseline: `0.6.11`)
- `langchain-core>=1.9.0,<2.0.0` (tested baseline: `1.9.5`)

## Installation (Local Monorepo)

Neither `trustlayer` nor `trustlayer-langgraph` is published to PyPI. Install both packages locally in editable mode inside an isolated virtual environment from the repository root:

```powershell
pip install -e ./sdk
pip install -e ./integrations/langgraph
```

To build distribution artifacts (`wheel` and `sdist`) in a separate environment where `build` is installed:

```powershell
python -m venv .build-venv
.build-venv\Scripts\python.exe -m pip install build
.build-venv\Scripts\python.exe -m build integrations/langgraph
```

## Synchronous Usage (`invoke()`)

```python
import os

from trustlayer import TrustLayer
from trustlayer_langgraph import RedactionConfig, instrument_graph

with TrustLayer(
    api_url="http://localhost:8000",
    project_id="11111111-1111-1111-1111-111111111111",
    agent_id="22222222-2222-2222-2222-222222222222",
    api_key=os.environ.get("TRUSTLAYER_API_KEY"),  # sent as X-API-Key header
    timeout=10.0,
    on_error="log",
) as client:
    instrumented = instrument_graph(
        graph,
        client=client,
        redaction_config=RedactionConfig(),  # safe privacy defaults (capture disabled)
        capture_internal_chains=False,
    )
    result = instrumented.invoke({"messages": ["Where is my order?"]})
```

## Asynchronous Usage (`ainvoke()`)

```python
import asyncio

from trustlayer import AsyncTrustLayer
from trustlayer_langgraph import RedactionConfig, instrument_graph


async def main() -> None:
    async with AsyncTrustLayer(
        api_url="http://localhost:8000",
        project_id="11111111-1111-1111-1111-111111111111",
        agent_id="22222222-2222-2222-2222-222222222222",
        timeout=10.0,
        on_error="log",
    ) as client:
        instrumented = instrument_graph(
            graph,
            client=client,
            redaction_config=RedactionConfig(),
        )
        result = await instrumented.ainvoke({"messages": ["Where is my order?"]})
        print(result)


asyncio.run(main())
```

`ainvoke()` uses `AsyncTrustLayerCallbackHandler` and `AsyncHTTPTransport` (`httpx.AsyncClient`) so trace submission never blocks the event loop. On `asyncio.CancelledError`, the handler finalizes the trace as `failed` and re-raises immediately without performing network I/O during cancellation.

### Passing Explicit Transports

Because `TrustLayer` and `AsyncTrustLayer` keep `_transport` private, callers supplying a custom `httpx.MockTransport` or reusing a connection pool can pass `transport=` (for `invoke()` / `stream()`) or `async_transport=` (for `ainvoke()` / `astream()` / `astream_events()`) explicitly to `instrument_graph(...)`. When omitted, the wrapper creates and closes a public `HTTPTransport` / `AsyncHTTPTransport` per submission.

## Streaming Usage

All streaming methods create a fresh callback handler and trace per invocation, preserve developer-supplied callbacks and config, yield original chunks/events unchanged in order, **do not buffer the full stream in memory**, and submit **exactly one** trace when the stream reaches a terminal state.

### Synchronous `stream()`

```python
from contextlib import closing

with closing(
    instrumented.stream({"messages": ["Where is my order?"]}, stream_mode="updates")
) as chunks:
    for chunk in chunks:
        print(chunk)
```

Using `contextlib.closing(...)` guarantees prompt iterator cleanup and trace finalization if your loop exits early (e.g., `break` or an exception inside the consumer body).

### Asynchronous `astream()`

```python
async for chunk in instrumented.astream(
    {"messages": ["Where is my order?"]},
    stream_mode="updates",
):
    print(chunk)
```

### Asynchronous `astream_events()`

```python
async for event in instrumented.astream_events(
    {"messages": ["Where is my order?"]},
    version="v2",
):
    print(event["event"], event["name"])
```

- `version="v2"` is the default and verified non-deprecated version for `langgraph==0.6.11` / `langchain-core==1.9.5`.
- `version="v1"` is forwarded but emits LangChain's deprecation warning.
- `version="v3"` is **not** supported by the installed `langchain-core==1.9.5` runtime (LangChain returns an unsupported coroutine rather than an async iterator).
- All filtering arguments (`include_names`, `include_types`, `include_tags`, `exclude_names`, `exclude_types`, `exclude_tags`, etc.) are forwarded unchanged.
- **No double counting:** `astream_events()` relies exclusively on the attached `AsyncTrustLayerCallbackHandler` to record spans, LLM calls, and tool calls — yielded stream events are passed straight through without creating duplicate telemetry records.

## Nested Graphs, Span Hierarchy & Callback Preservation

- **Root & nested subgraphs:** Recorded as `agent` spans preserving `parent_span_id` relationships.
- **Graph nodes:** Recorded as `chain` spans with `langgraph_node`, `langgraph_step`, `langgraph_path`, and `tags` metadata.
- **LLM & tool calls:** Recorded as `llm` and `tool` child spans with corresponding `LLMCallRecord` / `ToolCallRecord` entries.
- **Internal chains:** Skipped by default (`capture_internal_chains=False`); descendants re-attach to the nearest captured ancestor so no orphan spans are created.
- **Limits:** Enforces Phase 3A caps (`500` spans, `500` LLM calls, `500` tool calls, max depth `64`).
- **Callback preservation:** Shallow-copies `config` before appending the TrustLayer handler. Existing `list`/`tuple` callback collections and `BaseCallbackManager` instances are copied and never mutated.

## Concurrent Execution Isolation

- Every invocation of `invoke()`, `ainvoke()`, `stream()`, `astream()`, and `astream_events()` creates a **fresh** callback handler and trace record.
- `TrustLayerCallbackHandler` guards its internal state with a `threading.Lock` so parallel graph branches and concurrent threads stay isolated.
- `AsyncTrustLayerCallbackHandler` shares no mutable state across concurrent `asyncio.gather()` tasks.

## LLM & Tool Call Capture

### LLM Calls (`LLMCallRecord`)
- Captured across `on_chat_model_start`, `on_llm_start`, `on_llm_end`, and `on_llm_error`.
- Deduplicated per `run_id` so overlapping chat-model/LLM callbacks produce exactly **one** `llm` span and **one** `LLMCallRecord`.
- Provider and model names use defensive metadata fallbacks (`ls_provider`, `_type`, `ls_model_name`, `model_name`, `model`) and explicitly record `"unknown"` when absent.
- **Token usage limitation:** Prefers `AIMessage.usage_metadata`, falling back to `llm_output["token_usage"]`. Because the backend schema defines `input_tokens` and `output_tokens` as non-null integers (`>= 0`), missing usage is stored as `0` with `response_metadata["usage_reported"] = False`.
- **Estimated cost limitation:** Monetary cost is **never invented** from hardcoded pricing. `estimated_cost` stays `None` unless explicitly supplied as a valid `Decimal` fitting `NUMERIC(12, 6)`.
- Failed LLM calls mark the `llm` span `failed` and record `response_metadata["status"] = "failed"` and `error_type`.

### Tool Calls (`ToolCallRecord`)
- Captured across `on_tool_start`, `on_tool_end`, and `on_tool_error`.
- Arguments and results are normalized to JSON-safe dicts (or `None` for results) to satisfy the Phase 3A contract.
- With default privacy settings, `arguments` is stored as `{}` and `result` is stored as `None`.
- Failed tools mark both the `tool` span and `ToolCallRecord` as `failed` with truncated `error_message`.

## Privacy & Redaction Defaults

`RedactionConfig` defaults to **not capturing payloads**:
- `capture_inputs = False`
- `capture_outputs = False`
- `capture_tool_arguments = False`
- `capture_tool_results = False`
- `max_string_length = 2000`
- `redact_keys`: `api_key`, `authorization`, `password`, `secret`, `token`, `access_token`, `client_secret` (case-insensitive recursive redaction to `"[REDACTED]"`)

Developers must explicitly opt in to capture inputs, outputs, tool arguments, or tool results. Original input objects are never mutated, and request/response headers, API keys, and raw payloads are never printed or logged.

**Redaction limitation:** Key-based redaction only masks dictionary values whose keys match `redact_keys`. It cannot guarantee detection of every secret, token, or personal identifier embedded inside arbitrary free-text strings, prompts, tool outputs, or exception messages.

## Error Handling, Stream Closure & Cancellation

- **Default (`on_error="log"`):** Telemetry failures log a safe warning (external trace ID, error class, HTTP status code) without breaking graph execution.
- **`on_error="ignore"`:** Submission failures are silently suppressed.
- **`on_error="raise"`:** Submission failures propagate on normally completed runs. When the graph itself raises, the wrapper marks the trace `failed`, attempts submission safely, and **always re-raises the original graph exception**.
- **Early consumer closure (`close()` / `aclose()`):** Because `TraceStatus` only supports `running`, `completed`, and `failed` (no `cancelled`/`interrupted` status), early-closed streams are finalized as **`failed`** (never `completed`) with `metadata["interrupted"] = True`, `metadata["interruption_reason"]`, and `error_message` starting with `StreamInterrupted:`.
- **Task cancellation (`asyncio.CancelledError`):** Closes the underlying async iterator safely where supported, finalizes the trace as `failed` with `interruption_reason="task cancelled"`, and re-raises `CancelledError` immediately without network I/O.
- **Never-started / abandoned iterators:** A generator discarded before its first `next()` / `__anext__()` never starts a trace. An iterator abandoned mid-stream without `close()` / `aclose()` (or `contextlib.closing`) relies on garbage collection for finalization; no background threads or unmanaged cleanup tasks are created.

## Verification Status & Limitations

**Implemented & Verified (local baseline):**
- Sync/async `invoke()`, `ainvoke()`, `stream()`, `astream()`, `astream_events(version="v2")`.
- Nested subgraphs, parallel branches, LLM/tool record capture, deduplication, privacy defaults, error policies, concurrent thread/task isolation, early closure, cancellation, Phase 3A contract validation, and live FastAPI + PostgreSQL 16 round-trips.

**Known Limitations:**
- Not published to PyPI; install from the local monorepo.
- Tested with deterministic `GenericFakeChatModel`, custom fake models, fake sync/async tools, and `StateGraph` fixtures — live third-party provider SDK payloads (OpenAI, Anthropic, Gemini) are not yet tested.
- `astream_events(version="v3")` is not implemented in `langchain-core==1.9.5`.
- No dedicated `cancelled`/`interrupted` backend `TraceStatus`.
- No automatic pricing/cost calculation.
- Missing token counts map to `0` with `usage_reported=False`.
- Public SDK transport accessor is not exposed yet; pass `transport=` / `async_transport=` explicitly when customizing transports.

**Future Work:**
- Live third-party provider verification and optional public SDK transport accessors.
- Package publishing once `trustlayer` reaches public release readiness.

## Testing & Lint

```powershell
pytest -c integrations/langgraph/pyproject.toml integrations/langgraph/tests -v
ruff check --config integrations/langgraph/pyproject.toml integrations/langgraph
```
