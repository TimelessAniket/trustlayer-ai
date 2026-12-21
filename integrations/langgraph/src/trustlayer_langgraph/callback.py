"""Thread-safe LangChain/LangGraph callback handler capturing execution-tree spans."""

from __future__ import annotations

import threading
import time
import uuid
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from trustlayer import (
    MAX_LLM_CALLS_PER_TRACE,
    MAX_SPANS_PER_TRACE,
    MAX_TOOL_CALLS_PER_TRACE,
    LLMCallRecord,
    SDKConfig,
    SpanRecord,
    SpanStatus,
    SpanType,
    ToolCallRecord,
    ToolCallStatus,
    TraceRecord,
    TraceStatus,
    TrustLayerStateError,
    TrustLayerValidationError,
    serialize_trace,
)

from trustlayer_langgraph.extractors import (
    extract_llm_metadata,
    normalize_tool_input,
    normalize_tool_output,
    to_json_safe,
)
from trustlayer_langgraph.redaction import RedactionConfig, apply_capture_policy, redact_value

MAX_ERROR_MESSAGE_LENGTH = 1000
MAX_TRACE_ERROR_LENGTH = 2000


def _truncate(text: str, limit: int) -> str:
    return text[:limit] if len(text) > limit else text


def _normalize_run_key(run_id: UUID | str | None) -> str | None:
    if run_id is None:
        return None
    return str(run_id)


def _to_uuid_str(raw: str) -> str:
    try:
        return str(uuid.UUID(raw))
    except ValueError:
        return str(uuid.uuid4())


def _safe_span_name(
    *,
    name: str | None,
    serialized: dict[str, Any] | None,
    metadata: dict[str, Any] | None,
    default: str,
) -> str:
    if isinstance(name, str) and name.strip():
        return name.strip()[:255]
    if isinstance(serialized, dict):
        ser_name = serialized.get("name")
        if isinstance(ser_name, str) and ser_name.strip():
            return ser_name.strip()[:255]
        ser_id = serialized.get("id")
        if isinstance(ser_id, list) and ser_id and isinstance(ser_id[-1], str):
            cleaned = ser_id[-1].strip()
            if cleaned:
                return cleaned[:255]
    if isinstance(metadata, dict):
        node = metadata.get("langgraph_node")
        if isinstance(node, str) and node.strip():
            return node.strip()[:255]
    return default


def _build_span_metadata(
    *,
    metadata: dict[str, Any] | None,
    tags: list[str] | None,
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if isinstance(metadata, dict):
        for key in ("langgraph_node", "langgraph_step", "langgraph_path"):
            if key in metadata and metadata[key] is not None:
                out[key] = to_json_safe(metadata[key])
    if tags:
        out["tags"] = [str(tag) for tag in tags]
    return out


class TrustLayerCallbackHandler(BaseCallbackHandler):
    """Per-invocation callback handler that records LangGraph execution trees as spans.

    Uses explicit ``run_id`` / ``parent_run_id`` tracking guarded by a lock so
    parallel branch execution inside a graph never corrupts span relationships.
    Never logs prompts, messages, tool arguments, tool outputs, or credentials.
    """

    def __init__(
        self,
        config: SDKConfig,
        *,
        redaction_config: RedactionConfig | None = None,
        capture_internal_chains: bool = False,
        external_trace_id: str | None = None,
        root_span_name: str | None = None,
    ) -> None:
        super().__init__()
        if not isinstance(config, SDKConfig):
            raise TrustLayerValidationError("config must be an SDKConfig instance.")
        self.config = config
        self.redaction_config = (
            RedactionConfig() if redaction_config is None else redaction_config
        )
        self.capture_internal_chains = bool(capture_internal_chains)
        self._configured_external_trace_id = external_trace_id
        self._configured_root_span_name = root_span_name

        self._lock = threading.Lock()
        self._run_to_span_id: dict[str, str] = {}
        self._skipped_parent_map: dict[str, str | None] = {}
        self._started_run_ids: set[str] = set()
        self._finished_run_ids: set[str] = set()
        self._active_spans: dict[str, tuple[SpanRecord, int]] = {}
        self._spans: list[SpanRecord] = []
        self._llm_calls: list[LLMCallRecord] = []
        self._tool_calls: list[ToolCallRecord] = []
        self._pending_llm_starts: dict[str, dict[str, Any]] = {}
        self._recorded_llm_run_ids: set[str] = set()
        self._pending_tool_starts: dict[str, dict[str, Any]] = {}
        self._recorded_tool_run_ids: set[str] = set()
        self._root_run_key: str | None = None
        self._trace_record: TraceRecord | None = None
        self._trace_start_monotonic_ns: int | None = None
        self._trace_finished = False
        self._trace_input: dict[str, Any] | None = None
        self._trace_output: dict[str, Any] | None = None

    @property
    def trace_record(self) -> TraceRecord | None:
        with self._lock:
            return self._trace_record

    @property
    def spans(self) -> list[SpanRecord]:
        with self._lock:
            return list(self._spans)

    @property
    def llm_calls(self) -> list[LLMCallRecord]:
        with self._lock:
            return list(self._llm_calls)

    @property
    def tool_calls(self) -> list[ToolCallRecord]:
        with self._lock:
            return list(self._tool_calls)

    @property
    def is_finished(self) -> bool:
        with self._lock:
            return self._trace_finished

    def _ensure_trace_started_locked(
        self,
        *,
        run_key: str,
        input_data: dict[str, Any] | None = None,
    ) -> None:
        if self._trace_record is not None:
            return
        ext_id = self._configured_external_trace_id
        if ext_id is None:
            ext_id = f"langgraph:{_to_uuid_str(run_key)}"
        self._trace_record = TraceRecord(
            project_id=self.config.project_id,
            agent_id=self.config.agent_id,
            external_trace_id=ext_id[:255],
            status=TraceStatus.RUNNING,
            input_data=input_data,
            start_time=datetime.now(UTC),
        )
        self._trace_start_monotonic_ns = time.monotonic_ns()
        self._root_run_key = run_key

    def _resolve_parent_span_id_locked(self, parent_run_key: str | None) -> str | None:
        key = parent_run_key
        visited: set[str] = set()
        while key is not None and key not in visited:
            visited.add(key)
            if key in self._run_to_span_id:
                return self._run_to_span_id[key]
            if key in self._skipped_parent_map:
                key = self._skipped_parent_map[key]
            else:
                break
        if self._root_run_key is not None and self._root_run_key in self._run_to_span_id:
            return self._run_to_span_id[self._root_run_key]
        return None

    def _should_capture_chain(
        self,
        *,
        is_root: bool,
        metadata: dict[str, Any] | None,
        tags: list[str] | None,
    ) -> tuple[bool, SpanType]:
        if is_root:
            return True, SpanType.AGENT
        tag_list = tags or []
        if any(str(tag).startswith("seq:step:") for tag in tag_list):
            return True, SpanType.AGENT
        if isinstance(metadata, dict) and metadata.get("langgraph_node"):
            return True, SpanType.CHAIN
        if any(str(tag).startswith("graph:step:") for tag in tag_list):
            return True, SpanType.CHAIN
        if self.capture_internal_chains:
            return True, SpanType.CHAIN
        return False, SpanType.CHAIN

    def _start_span_locked(
        self,
        *,
        run_key: str,
        parent_run_key: str | None,
        name: str,
        span_type: SpanType,
        input_data: dict[str, Any] | None,
        metadata: dict[str, Any],
    ) -> None:
        if run_key in self._started_run_ids:
            return
        if len(self._spans) >= MAX_SPANS_PER_TRACE:
            self._skipped_parent_map[run_key] = parent_run_key
            return

        span_id = _to_uuid_str(run_key)
        # Ensure uniqueness even if a non-UUID run_id collided unexpectedly.
        if span_id in self._run_to_span_id.values():
            span_id = str(uuid.uuid4())

        is_root = self._root_run_key is None or run_key == self._root_run_key
        parent_span_id = None if is_root else self._resolve_parent_span_id_locked(parent_run_key)
        if parent_span_id == span_id:
            parent_span_id = None

        record = SpanRecord(
            name=name,
            span_type=span_type,
            span_id=span_id,
            parent_span_id=parent_span_id,
            status=SpanStatus.RUNNING,
            input_data=input_data,
            metadata=metadata,
            start_time=datetime.now(UTC),
        )
        self._started_run_ids.add(run_key)
        self._run_to_span_id[run_key] = span_id
        self._active_spans[run_key] = (record, time.monotonic_ns())
        self._spans.append(record)

    def _finish_span_locked(
        self,
        *,
        run_key: str | None,
        status: SpanStatus,
        output_data: dict[str, Any] | None = None,
        error: BaseException | None = None,
    ) -> SpanRecord | None:
        if run_key is None or run_key in self._finished_run_ids:
            return None
        active = self._active_spans.pop(run_key, None)
        if active is None:
            return None
        record, start_mono_ns = active
        end_time = datetime.now(UTC)
        if end_time < record.start_time:
            end_time = record.start_time
        record.end_time = end_time
        record.latency_ms = max(0, (time.monotonic_ns() - start_mono_ns) // 1_000_000)

        if output_data is not None:
            record.output_data = output_data
        if error is not None:
            record.status = SpanStatus.FAILED
            record.metadata["error_type"] = type(error).__name__
            record.metadata["error_message"] = _truncate(str(error), MAX_ERROR_MESSAGE_LENGTH)
        else:
            record.status = status

        self._finished_run_ids.add(run_key)

        if run_key == self._root_run_key and self._trace_record is not None:
            if output_data is not None:
                self._trace_output = output_data
            if error is not None:
                self._trace_record.status = TraceStatus.FAILED
                self._trace_record.error_message = _truncate(
                    f"{type(error).__name__}: {error}",
                    MAX_TRACE_ERROR_LENGTH,
                )
        return record

    def _record_llm_call_locked(
        self,
        *,
        run_key: str | None,
        span_record: SpanRecord | None,
        response: Any = None,
        error: BaseException | None = None,
        estimated_cost: Any = None,
    ) -> None:
        if run_key is None or run_key in self._recorded_llm_run_ids:
            return
        span_id = self._run_to_span_id.get(run_key)
        if span_id is None or len(self._llm_calls) >= MAX_LLM_CALLS_PER_TRACE:
            self._pending_llm_starts.pop(run_key, None)
            return

        start_info = self._pending_llm_starts.pop(run_key, {})
        meta = extract_llm_metadata(
            serialized=start_info.get("serialized"),
            metadata=start_info.get("metadata"),
            invocation_params=start_info.get("invocation_params"),
            response=response,
            estimated_cost=estimated_cost,
        )
        usage_reported = any(
            v is not None for v in (meta.input_tokens, meta.output_tokens, meta.total_tokens)
        )
        input_tokens = meta.input_tokens if meta.input_tokens is not None else 0
        output_tokens = meta.output_tokens if meta.output_tokens is not None else 0
        token_sum = input_tokens + output_tokens
        total_tokens = (
            token_sum
            if meta.total_tokens is None or meta.total_tokens < token_sum
            else meta.total_tokens
        )

        req_meta = redact_value(meta.request_metadata, self.redaction_config)
        resp_meta = redact_value(meta.response_metadata, self.redaction_config)
        resp_meta["usage_reported"] = usage_reported
        if error is not None:
            resp_meta["status"] = "failed"
            resp_meta["error_type"] = type(error).__name__

        call = LLMCallRecord(
            span_id=span_id,
            provider=meta.provider[:100],
            model_name=meta.model_name[:255],
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            estimated_cost=meta.estimated_cost,
            latency_ms=span_record.latency_ms if span_record is not None else None,
            request_metadata=req_meta,
            response_metadata=resp_meta,
        )
        self._recorded_llm_run_ids.add(run_key)
        self._llm_calls.append(call)

    def _record_tool_call_locked(
        self,
        *,
        run_key: str | None,
        span_record: SpanRecord | None,
        status: ToolCallStatus,
        output_data: dict[str, Any] | None = None,
        error: BaseException | None = None,
    ) -> None:
        if run_key is None or run_key in self._recorded_tool_run_ids:
            return
        span_id = self._run_to_span_id.get(run_key)
        if span_id is None or len(self._tool_calls) >= MAX_TOOL_CALLS_PER_TRACE:
            self._pending_tool_starts.pop(run_key, None)
            return

        start_info = self._pending_tool_starts.pop(run_key, {})
        tool_name = start_info.get("tool_name") or (
            span_record.name if span_record is not None else "tool"
        )
        arguments = start_info.get("arguments")
        safe_args = arguments if isinstance(arguments, dict) else {}
        error_msg = _truncate(str(error), MAX_ERROR_MESSAGE_LENGTH) if error is not None else None

        call = ToolCallRecord(
            span_id=span_id,
            tool_name=str(tool_name)[:255],
            arguments=safe_args,
            result=output_data if error is None else None,
            status=status,
            error_message=error_msg,
            latency_ms=span_record.latency_ms if span_record is not None else None,
        )
        self._recorded_tool_run_ids.add(run_key)
        self._tool_calls.append(call)

    def _capture_input(self, raw: Any, *, is_tool: bool = False) -> dict[str, Any] | None:
        enabled = (
            self.redaction_config.capture_tool_arguments
            if is_tool
            else self.redaction_config.capture_inputs
        )
        if not enabled or raw is None:
            return None
        normalized = normalize_tool_input(raw)
        return apply_capture_policy(normalized, enabled=True, config=self.redaction_config)

    def _capture_output(self, raw: Any, *, is_tool: bool = False) -> dict[str, Any] | None:
        enabled = (
            self.redaction_config.capture_tool_results
            if is_tool
            else self.redaction_config.capture_outputs
        )
        if not enabled or raw is None:
            return None
        normalized = normalize_tool_output(raw)
        return apply_capture_policy(normalized, enabled=True, config=self.redaction_config)

    def on_chain_start(
        self,
        serialized: dict[str, Any],
        inputs: dict[str, Any],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        run_key = _normalize_run_key(run_id)
        parent_key = _normalize_run_key(parent_run_id)
        if run_key is None:
            return

        with self._lock:
            is_root = parent_key is None and self._root_run_key is None
            should_capture, span_type = self._should_capture_chain(
                is_root=is_root,
                metadata=metadata,
                tags=tags,
            )
            if not should_capture:
                self._skipped_parent_map[run_key] = parent_key
                return

            captured_input = self._capture_input(inputs, is_tool=False)
            if is_root:
                self._trace_input = captured_input
                self._ensure_trace_started_locked(run_key=run_key, input_data=captured_input)

            name_kw = kwargs.get("name")
            if is_root and self._configured_root_span_name:
                span_name = self._configured_root_span_name[:255]
            else:
                span_name = _safe_span_name(
                    name=name_kw if isinstance(name_kw, str) else None,
                    serialized=serialized,
                    metadata=metadata,
                    default="LangGraph" if is_root else "chain",
                )
            self._start_span_locked(
                run_key=run_key,
                parent_run_key=parent_key,
                name=span_name,
                span_type=span_type,
                input_data=captured_input,
                metadata=_build_span_metadata(metadata=metadata, tags=tags),
            )

    def on_chain_end(
        self,
        outputs: dict[str, Any],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        _ = (parent_run_id, kwargs)
        run_key = _normalize_run_key(run_id)
        with self._lock:
            self._finish_span_locked(
                run_key=run_key,
                status=SpanStatus.COMPLETED,
                output_data=self._capture_output(outputs, is_tool=False),
            )

    def on_chain_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        _ = (parent_run_id, kwargs)
        run_key = _normalize_run_key(run_id)
        with self._lock:
            self._finish_span_locked(
                run_key=run_key,
                status=SpanStatus.FAILED,
                error=error,
            )

    def on_chat_model_start(
        self,
        serialized: dict[str, Any],
        messages: list[list[Any]],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        run_key = _normalize_run_key(run_id)
        parent_key = _normalize_run_key(parent_run_id)
        if run_key is None:
            return
        with self._lock:
            if run_key in self._started_run_ids:
                return
            self._ensure_trace_started_locked(run_key=run_key)
            name_kw = kwargs.get("name")
            span_name = _safe_span_name(
                name=name_kw if isinstance(name_kw, str) else None,
                serialized=serialized,
                metadata=metadata,
                default="chat_model",
            )
            inv_params = kwargs.get("invocation_params")
            self._pending_llm_starts[run_key] = {
                "serialized": serialized,
                "metadata": metadata,
                "invocation_params": inv_params if isinstance(inv_params, dict) else None,
            }
            self._start_span_locked(
                run_key=run_key,
                parent_run_key=parent_key,
                name=span_name,
                span_type=SpanType.LLM,
                input_data=self._capture_input({"messages": messages}, is_tool=False),
                metadata=_build_span_metadata(metadata=metadata, tags=tags),
            )

    def on_llm_start(
        self,
        serialized: dict[str, Any],
        prompts: list[str],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        run_key = _normalize_run_key(run_id)
        parent_key = _normalize_run_key(parent_run_id)
        if run_key is None:
            return
        with self._lock:
            if run_key in self._started_run_ids:
                return
            self._ensure_trace_started_locked(run_key=run_key)
            name_kw = kwargs.get("name")
            span_name = _safe_span_name(
                name=name_kw if isinstance(name_kw, str) else None,
                serialized=serialized,
                metadata=metadata,
                default="llm",
            )
            inv_params = kwargs.get("invocation_params")
            self._pending_llm_starts[run_key] = {
                "serialized": serialized,
                "metadata": metadata,
                "invocation_params": inv_params if isinstance(inv_params, dict) else None,
            }
            self._start_span_locked(
                run_key=run_key,
                parent_run_key=parent_key,
                name=span_name,
                span_type=SpanType.LLM,
                input_data=self._capture_input({"prompts": prompts}, is_tool=False),
                metadata=_build_span_metadata(metadata=metadata, tags=tags),
            )

    def on_llm_end(
        self,
        response: Any,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        _ = (parent_run_id, tags)
        run_key = _normalize_run_key(run_id)
        with self._lock:
            span_record = self._finish_span_locked(
                run_key=run_key,
                status=SpanStatus.COMPLETED,
                output_data=self._capture_output(
                    getattr(response, "llm_output", None),
                    is_tool=False,
                ),
            )
            self._record_llm_call_locked(
                run_key=run_key,
                span_record=span_record,
                response=response,
                estimated_cost=kwargs.get("estimated_cost"),
            )

    def on_llm_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        _ = (parent_run_id, tags, kwargs)
        run_key = _normalize_run_key(run_id)
        with self._lock:
            span_record = self._finish_span_locked(
                run_key=run_key,
                status=SpanStatus.FAILED,
                error=error,
            )
            self._record_llm_call_locked(
                run_key=run_key,
                span_record=span_record,
                error=error,
            )

    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        inputs: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> None:
        run_key = _normalize_run_key(run_id)
        parent_key = _normalize_run_key(parent_run_id)
        if run_key is None:
            return
        raw_input: Any = inputs if inputs is not None else input_str
        with self._lock:
            if run_key in self._started_run_ids:
                return
            self._ensure_trace_started_locked(run_key=run_key)
            name_kw = kwargs.get("name")
            span_name = _safe_span_name(
                name=name_kw if isinstance(name_kw, str) else None,
                serialized=serialized,
                metadata=metadata,
                default="tool",
            )
            captured_args = self._capture_input(raw_input, is_tool=True)
            self._pending_tool_starts[run_key] = {
                "tool_name": span_name,
                "arguments": captured_args if captured_args is not None else {},
            }
            self._start_span_locked(
                run_key=run_key,
                parent_run_key=parent_key,
                name=span_name,
                span_type=SpanType.TOOL,
                input_data=captured_args,
                metadata=_build_span_metadata(metadata=metadata, tags=tags),
            )

    def on_tool_end(
        self,
        output: Any,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        _ = (parent_run_id, kwargs)
        run_key = _normalize_run_key(run_id)
        with self._lock:
            captured_output = self._capture_output(output, is_tool=True)
            span_record = self._finish_span_locked(
                run_key=run_key,
                status=SpanStatus.COMPLETED,
                output_data=captured_output,
            )
            self._record_tool_call_locked(
                run_key=run_key,
                span_record=span_record,
                status=ToolCallStatus.COMPLETED,
                output_data=captured_output,
            )

    def on_tool_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        _ = (parent_run_id, kwargs)
        run_key = _normalize_run_key(run_id)
        with self._lock:
            span_record = self._finish_span_locked(
                run_key=run_key,
                status=SpanStatus.FAILED,
                error=error,
            )
            self._record_tool_call_locked(
                run_key=run_key,
                span_record=span_record,
                status=ToolCallStatus.FAILED,
                error=error,
            )

    def finalize(
        self,
        *,
        error: BaseException | None = None,
        output_data: Any = None,
        interrupted_reason: str | None = None,
    ) -> TraceRecord:
        """Finalize any remaining open spans and the root trace record."""
        with self._lock:
            if self._trace_finished and self._trace_record is not None:
                return self._trace_record

            if self._trace_record is None:
                self._ensure_trace_started_locked(run_key=str(uuid.uuid4()))

            assert self._trace_record is not None
            clean_reason = (
                _truncate(interrupted_reason.strip(), MAX_ERROR_MESSAGE_LENGTH)
                if isinstance(interrupted_reason, str) and interrupted_reason.strip()
                else None
            )
            is_interrupted = clean_reason is not None

            remaining_keys = list(self._active_spans.keys())
            for key in reversed(remaining_keys):
                span_record = self._finish_span_locked(
                    run_key=key,
                    status=(
                        SpanStatus.FAILED
                        if (error is not None or is_interrupted)
                        else SpanStatus.COMPLETED
                    ),
                    error=error,
                )
                if span_record is not None and is_interrupted:
                    span_record.metadata["interrupted"] = True
                    span_record.metadata["interruption_reason"] = clean_reason

            if is_interrupted and self._root_run_key is not None:
                root_span_id = self._run_to_span_id.get(self._root_run_key)
                if root_span_id is not None:
                    for span_record in self._spans:
                        if span_record.span_id == root_span_id:
                            span_record.metadata["interrupted"] = True
                            span_record.metadata["interruption_reason"] = clean_reason
                            break

            end_time = datetime.now(UTC)
            if end_time < self._trace_record.start_time:
                end_time = self._trace_record.start_time
            self._trace_record.end_time = end_time
            if self._trace_start_monotonic_ns is not None:
                elapsed_ns = time.monotonic_ns() - self._trace_start_monotonic_ns
                self._trace_record.total_latency_ms = max(0, elapsed_ns // 1_000_000)

            if output_data is not None and self._trace_output is None:
                self._trace_output = self._capture_output(output_data, is_tool=False)
            if self._trace_output is not None:
                self._trace_record.output_data = self._trace_output

            if error is not None:
                self._trace_record.status = TraceStatus.FAILED
                err_text = str(error).strip()
                if err_text:
                    msg = f"{type(error).__name__}: {err_text}"
                elif clean_reason is not None:
                    msg = f"{type(error).__name__}: {clean_reason}"
                else:
                    msg = type(error).__name__
                self._trace_record.error_message = _truncate(msg, MAX_TRACE_ERROR_LENGTH)
            elif is_interrupted:
                self._trace_record.status = TraceStatus.FAILED
                self._trace_record.error_message = _truncate(
                    f"StreamInterrupted: {clean_reason}",
                    MAX_TRACE_ERROR_LENGTH,
                )
            elif self._trace_record.status is TraceStatus.RUNNING:
                self._trace_record.status = TraceStatus.COMPLETED

            self._trace_finished = True
            return self._trace_record

    def build_payload(self) -> dict[str, Any]:
        """Serialize the finalized trace into the Phase 3A ingestion JSON payload."""
        with self._lock:
            if self._trace_record is None or not self._trace_finished:
                raise TrustLayerStateError(
                    "Cannot build payload before handler.finalize() is called."
                )
            return serialize_trace(
                self._trace_record,
                self._spans,
                self._llm_calls,
                self._tool_calls,
                open_span_count=len(self._active_spans),
            )
