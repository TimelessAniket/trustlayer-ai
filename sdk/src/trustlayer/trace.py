"""In-memory synchronous trace lifecycle management."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from decimal import Decimal
from types import TracebackType
from typing import TYPE_CHECKING, Any

from trustlayer.config import SDKConfig
from trustlayer.context import get_current_span_id
from trustlayer.errors import (
    TrustLayerAPIError,
    TrustLayerError,
    TrustLayerStateError,
    TrustLayerValidationError,
)
from trustlayer.models import (
    IngestionReceipt,
    LLMCallRecord,
    SpanRecord,
    SpanStatus,
    SpanType,
    ToolCallRecord,
    ToolCallStatus,
    TraceRecord,
    TraceStatus,
    _validate_dict,
)
from trustlayer.serializer import (
    MAX_LLM_CALLS_PER_TRACE,
    MAX_SPANS_PER_TRACE,
    MAX_TOOL_CALLS_PER_TRACE,
    serialize_trace,
)
from trustlayer.span import SpanContext

if TYPE_CHECKING:
    from trustlayer.async_transport import AsyncHTTPTransport
    from trustlayer.transport import HTTPTransport

logger = logging.getLogger("trustlayer")

MAX_TRACE_ERROR_LENGTH = 2000


def _format_trace_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}"
    if len(text) > MAX_TRACE_ERROR_LENGTH:
        return text[:MAX_TRACE_ERROR_LENGTH]
    return text


class TraceContext:
    """In-memory lifecycle manager for a single TrustLayer trace."""

    def __init__(
        self,
        config: SDKConfig,
        *,
        external_trace_id: str | None = None,
        input_data: dict[str, Any] | None = None,
        output_data: dict[str, Any] | None = None,
        transport: HTTPTransport | None = None,
        async_transport: AsyncHTTPTransport | None = None,
        auto_submit: bool = False,
    ) -> None:
        if not isinstance(config, SDKConfig):
            raise TrustLayerValidationError("config must be an SDKConfig instance.")
        self.config = config
        self._transport = transport
        self._async_transport = async_transport
        self._auto_submit = auto_submit
        self.record = TraceRecord(
            project_id=config.project_id,
            agent_id=config.agent_id,
            external_trace_id=external_trace_id,
            status=TraceStatus.RUNNING,
            input_data=input_data,
            output_data=output_data,
            start_time=datetime.now(UTC),
        )
        self.spans: list[SpanRecord] = []
        self.llm_calls: list[LLMCallRecord] = []
        self.tool_calls: list[ToolCallRecord] = []
        self._open_spans: dict[str, SpanContext] = {}
        self._open_span_order: list[SpanContext] = []
        self._span_ids: set[str] = set()
        self._start_monotonic_ns = time.monotonic_ns()
        self._finished = False
        self._discarded = False
        self._submitted = False
        self._result: IngestionReceipt | None = None

    @property
    def status(self) -> TraceStatus:
        return self.record.status

    @property
    def is_finished(self) -> bool:
        return self._finished

    @property
    def is_discarded(self) -> bool:
        return self._discarded

    @property
    def is_submitted(self) -> bool:
        return self._submitted

    @property
    def result(self) -> IngestionReceipt | None:
        return self._result

    def _ensure_open(self) -> None:
        if self._discarded:
            raise TrustLayerStateError("Trace has been discarded.")
        if self._finished:
            raise TrustLayerStateError("Trace has already finished.")

    def _owns_span(self, span_id: str) -> bool:
        return span_id in self._span_ids

    def _on_span_started(self, span: SpanContext) -> None:
        if len(self.spans) >= MAX_SPANS_PER_TRACE:
            raise TrustLayerValidationError(
                f"Trace cannot exceed {MAX_SPANS_PER_TRACE} spans."
            )
        if span.span_id in self._span_ids:
            raise TrustLayerValidationError(
                f"Duplicate span_id '{span.span_id}' in trace."
            )
        self._span_ids.add(span.span_id)
        self.spans.append(span.record)
        self._open_spans[span.span_id] = span
        self._open_span_order.append(span)

    def _on_span_aborted(self, span: SpanContext) -> None:
        self._open_spans.pop(span.span_id, None)
        if span in self._open_span_order:
            self._open_span_order.remove(span)
        self._span_ids.discard(span.span_id)
        if span.record in self.spans:
            self.spans.remove(span.record)

    def _on_span_finished(self, span: SpanContext) -> None:
        self._open_spans.pop(span.span_id, None)
        if span in self._open_span_order:
            self._open_span_order.remove(span)

    def _add_llm_call(self, call: LLMCallRecord) -> None:
        self._ensure_open()
        if len(self.llm_calls) >= MAX_LLM_CALLS_PER_TRACE:
            raise TrustLayerValidationError(
                f"Trace cannot exceed {MAX_LLM_CALLS_PER_TRACE} LLM calls."
            )
        self.llm_calls.append(call)

    def _add_tool_call(self, call: ToolCallRecord) -> None:
        self._ensure_open()
        if len(self.tool_calls) >= MAX_TOOL_CALLS_PER_TRACE:
            raise TrustLayerValidationError(
                f"Trace cannot exceed {MAX_TOOL_CALLS_PER_TRACE} tool calls."
            )
        self.tool_calls.append(call)

    def _require_active_span(self) -> SpanContext:
        self._ensure_open()
        active_id = get_current_span_id()
        if active_id is None or active_id not in self._open_spans:
            raise TrustLayerStateError(
                "No active span found in this trace. Enter a span before recording calls."
            )
        return self._open_spans[active_id]

    def set_input(self, data: dict[str, Any]) -> None:
        """Set structured input JSON object for this trace."""
        self._ensure_open()
        validated = _validate_dict(data, "input_data")
        assert validated is not None
        self.record.input_data = validated

    def set_output(self, data: dict[str, Any]) -> None:
        """Set structured output JSON object for this trace."""
        self._ensure_open()
        validated = _validate_dict(data, "output_data")
        assert validated is not None
        self.record.output_data = validated

    def span(
        self,
        name: str,
        span_type: SpanType = SpanType.CUSTOM,
        *,
        span_id: str | None = None,
        input_data: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> SpanContext:
        """Create a SpanContext bound to this trace."""
        self._ensure_open()
        return SpanContext(
            self,
            name=name,
            span_type=span_type,
            span_id=span_id,
            input_data=input_data,
            metadata=metadata,
        )

    def record_llm_call(
        self,
        *,
        provider: str,
        model_name: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
        total_tokens: int | None = None,
        estimated_cost: Decimal | None = None,
        latency_ms: int | None = None,
        request_metadata: dict[str, Any] | None = None,
        response_metadata: dict[str, Any] | None = None,
    ) -> LLMCallRecord:
        """Attach an LLM call record to the currently active span."""
        active_span = self._require_active_span()
        return active_span.record_llm_call(
            provider=provider,
            model_name=model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            estimated_cost=estimated_cost,
            latency_ms=latency_ms,
            request_metadata=request_metadata,
            response_metadata=response_metadata,
        )

    def record_tool_call(
        self,
        *,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        result: dict[str, Any] | None = None,
        status: ToolCallStatus = ToolCallStatus.COMPLETED,
        error_message: str | None = None,
        latency_ms: int | None = None,
    ) -> ToolCallRecord:
        """Attach a tool call record to the currently active span."""
        active_span = self._require_active_span()
        return active_span.record_tool_call(
            tool_name=tool_name,
            arguments=arguments,
            result=result,
            status=status,
            error_message=error_message,
            latency_ms=latency_ms,
        )

    def _close_open_spans_on_abort(self, error: BaseException | None = None) -> None:
        while self._open_span_order:
            open_span = self._open_span_order[-1]
            open_span.finish(status=SpanStatus.FAILED, error=error)

    def finish(
        self,
        *,
        status: TraceStatus = TraceStatus.COMPLETED,
        error: BaseException | None = None,
        output_data: dict[str, Any] | None = None,
    ) -> TraceRecord:
        """Finalize trace timing and execution status."""
        self._ensure_open()
        if not isinstance(status, TraceStatus):
            raise TrustLayerValidationError("status must be a TraceStatus instance.")
        if error is None and self._open_spans:
            raise TrustLayerStateError(
                f"Cannot finish trace with {len(self._open_spans)} open span(s)."
            )
        if output_data is not None:
            _validate_dict(output_data, "output_data")
            self.record.output_data = output_data

        if error is not None and self._open_spans:
            self._close_open_spans_on_abort(error)

        end_time = datetime.now(UTC)
        if end_time < self.record.start_time:
            end_time = self.record.start_time
        self.record.end_time = end_time
        elapsed_ns = time.monotonic_ns() - self._start_monotonic_ns
        self.record.total_latency_ms = max(0, elapsed_ns // 1_000_000)

        if error is not None:
            self.record.status = TraceStatus.FAILED
            self.record.error_message = _format_trace_error(error)
        else:
            self.record.status = status

        self._finished = True
        return self.record

    def to_payload(self) -> dict[str, Any]:
        """Validate and serialize this completed trace into the Phase 3A JSON payload."""
        return serialize_trace(
            self.record,
            self.spans,
            self.llm_calls,
            self.tool_calls,
            discarded=self._discarded,
            open_span_count=len(self._open_spans),
        )

    def _log_submission_failure(self, exc: TrustLayerError) -> None:
        status = exc.status_code if isinstance(exc, TrustLayerAPIError) else None
        logger.warning(
            "TrustLayer trace submission failed "
            "(external_trace_id=%s, error_type=%s, status_code=%s)",
            self.record.external_trace_id,
            type(exc).__name__,
            status,
        )

    def _handle_submission_error(
        self,
        exc: TrustLayerError,
        *,
        suppress_errors: bool,
    ) -> None:
        if suppress_errors:
            if self.config.on_error != "ignore":
                self._log_submission_failure(exc)
            return
        if self.config.on_error == "raise":
            raise exc
        if self.config.on_error == "log":
            self._log_submission_failure(exc)

    def _validate_submit_state(self) -> None:
        if self._discarded:
            raise TrustLayerStateError("Cannot submit a discarded trace.")
        if self._submitted:
            raise TrustLayerStateError("Trace has already been submitted.")
        if not self._finished:
            raise TrustLayerStateError("Cannot submit an unfinished trace. Call finish() first.")

    def _submit_internal(self, *, suppress_errors: bool) -> IngestionReceipt | None:
        payload = self.to_payload()
        assert self._transport is not None
        try:
            receipt = self._transport.submit_trace(payload)
        except TrustLayerError as exc:
            self._handle_submission_error(exc, suppress_errors=suppress_errors)
            return None

        self._submitted = True
        self._result = receipt
        return receipt

    async def _asubmit_internal(self, *, suppress_errors: bool) -> IngestionReceipt | None:
        payload = self.to_payload()
        assert self._async_transport is not None
        try:
            receipt = await self._async_transport.submit_trace(payload)
        except TrustLayerError as exc:
            self._handle_submission_error(exc, suppress_errors=suppress_errors)
            return None

        self._submitted = True
        self._result = receipt
        return receipt

    def submit(self) -> IngestionReceipt | None:
        """Validate and synchronously submit this completed trace."""
        self._validate_submit_state()
        if self._transport is None:
            if self._async_transport is not None:
                raise TrustLayerStateError(
                    "Use 'await trace.asubmit()' for traces created with AsyncTrustLayer."
                )
            raise TrustLayerStateError("No HTTP transport is attached to this trace.")
        return self._submit_internal(suppress_errors=False)

    async def asubmit(self) -> IngestionReceipt | None:
        """Validate and asynchronously submit this completed trace."""
        self._validate_submit_state()
        if self._async_transport is None:
            if self._transport is not None:
                raise TrustLayerStateError(
                    "Use 'trace.submit()' for traces created with synchronous TrustLayer."
                )
            raise TrustLayerStateError("No async HTTP transport is attached to this trace.")
        return await self._asubmit_internal(suppress_errors=False)

    def discard(self) -> None:
        """Discard this trace and release any open span context tokens."""
        if self._submitted:
            raise TrustLayerStateError("Cannot discard a trace that has already been submitted.")
        if self._open_spans:
            self._close_open_spans_on_abort()
        self._discarded = True
        self.spans.clear()
        self.llm_calls.clear()
        self.tool_calls.clear()
        self._span_ids.clear()

    def __enter__(self) -> TraceContext:
        self._ensure_open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        _tb: TracebackType | None,
    ) -> bool:
        _ = exc_type
        if self._discarded:
            return False

        if not self._finished:
            if exc is not None:
                self.finish(status=TraceStatus.FAILED, error=exc)
            else:
                self.finish(status=TraceStatus.COMPLETED)

        if self._auto_submit and not self._submitted and self._transport is not None:
            self._submit_internal(suppress_errors=exc is not None)

        return False

    async def __aenter__(self) -> TraceContext:
        self._ensure_open()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        _tb: TracebackType | None,
    ) -> bool:
        _ = exc_type
        if self._discarded:
            return False

        if not self._finished:
            if exc is not None:
                self.finish(status=TraceStatus.FAILED, error=exc)
            else:
                self.finish(status=TraceStatus.COMPLETED)

        if self._auto_submit and not self._submitted and self._async_transport is not None:
            await self._asubmit_internal(suppress_errors=exc is not None)

        return False
