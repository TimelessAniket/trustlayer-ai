"""Synchronous span lifecycle and LLM/tool call recording."""

from __future__ import annotations

import time
from contextvars import Token
from datetime import UTC, datetime
from decimal import Decimal
from types import TracebackType
from typing import TYPE_CHECKING, Any

from trustlayer.context import get_current_span_id, get_span_stack, pop_span, push_span
from trustlayer.errors import TrustLayerStateError, TrustLayerValidationError
from trustlayer.models import (
    LLMCallRecord,
    SpanRecord,
    SpanStatus,
    SpanType,
    ToolCallRecord,
    ToolCallStatus,
    _validate_dict,
)
from trustlayer.serializer import MAX_SPAN_DEPTH

if TYPE_CHECKING:
    from trustlayer.trace import TraceContext

MAX_ERROR_MESSAGE_LENGTH = 1000


def _format_error_message(exc: BaseException) -> str:
    text = str(exc)
    if len(text) > MAX_ERROR_MESSAGE_LENGTH:
        return text[:MAX_ERROR_MESSAGE_LENGTH]
    return text


class SpanContext:
    """Context manager managing a single span within a trace."""

    def __init__(
        self,
        trace: TraceContext,
        name: str,
        span_type: SpanType = SpanType.CUSTOM,
        *,
        span_id: str | None = None,
        input_data: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self._trace = trace
        kwargs: dict[str, Any] = {
            "name": name,
            "span_type": span_type,
            "input_data": input_data,
            "metadata": {} if metadata is None else dict(metadata),
        }
        if span_id is not None:
            kwargs["span_id"] = span_id
        self.record = SpanRecord(**kwargs)
        self._token: Token[tuple[str, ...]] | None = None
        self._start_monotonic_ns: int | None = None
        self._started = False
        self._finished = False

    @property
    def span_id(self) -> str:
        return self.record.span_id

    @property
    def parent_span_id(self) -> str | None:
        return self.record.parent_span_id

    @property
    def status(self) -> SpanStatus:
        return self.record.status

    @property
    def is_active(self) -> bool:
        return self._started and not self._finished

    @property
    def is_finished(self) -> bool:
        return self._finished

    def _ensure_mutable(self) -> None:
        if self._finished:
            raise TrustLayerStateError(f"Span '{self.span_id}' is already finished.")
        self._trace._ensure_open()

    def start(self) -> SpanContext:
        """Start timing and activate this span in the current ContextVar stack."""
        if self._started:
            raise TrustLayerStateError(f"Span '{self.span_id}' has already been started.")
        if self._finished:
            raise TrustLayerStateError(f"Span '{self.span_id}' is already finished.")
        self._trace._ensure_open()

        if len(get_span_stack()) >= MAX_SPAN_DEPTH:
            raise TrustLayerValidationError(
                f"Span nesting depth exceeds maximum allowed ({MAX_SPAN_DEPTH})."
            )

        parent_id = get_current_span_id()
        if parent_id is not None and not self._trace._owns_span(parent_id):
            parent_id = None
        self.record.parent_span_id = parent_id
        self.record.status = SpanStatus.RUNNING
        self.record.start_time = datetime.now(UTC)

        # Register before pushing so duplicate span_id errors do not leak a stack token.
        self._trace._on_span_started(self)
        try:
            self._token = push_span(self.record.span_id)
        except Exception:
            self._trace._on_span_aborted(self)
            raise

        self._start_monotonic_ns = time.monotonic_ns()
        self._started = True
        return self

    def finish(
        self,
        *,
        status: SpanStatus = SpanStatus.COMPLETED,
        error: BaseException | None = None,
        output_data: dict[str, Any] | None = None,
    ) -> SpanRecord:
        """Finalize span timing, status, and restore the ContextVar stack."""
        if not self._started:
            raise TrustLayerStateError(f"Span '{self.span_id}' has not been started.")
        if self._finished:
            raise TrustLayerStateError(f"Span '{self.span_id}' is already finished.")
        if not isinstance(status, SpanStatus):
            raise TrustLayerValidationError("status must be a SpanStatus instance.")
        if output_data is not None:
            _validate_dict(output_data, "output_data")
            self.record.output_data = output_data

        try:
            end_time = datetime.now(UTC)
            if end_time < self.record.start_time:
                end_time = self.record.start_time
            self.record.end_time = end_time
            if self._start_monotonic_ns is not None:
                elapsed_ns = time.monotonic_ns() - self._start_monotonic_ns
                self.record.latency_ms = max(0, elapsed_ns // 1_000_000)

            if error is not None:
                self.record.status = SpanStatus.FAILED
                self.record.metadata["error_type"] = type(error).__name__
                self.record.metadata["error_message"] = _format_error_message(error)
            else:
                self.record.status = status
        finally:
            self._finished = True
            token = self._token
            self._token = None
            try:
                if token is not None:
                    pop_span(token)
            finally:
                self._trace._on_span_finished(self)

        return self.record

    def set_input(self, data: dict[str, Any]) -> None:
        """Set structured input JSON object for this span."""
        self._ensure_mutable()
        validated = _validate_dict(data, "input_data")
        assert validated is not None
        self.record.input_data = validated

    def set_output(self, data: dict[str, Any]) -> None:
        """Set structured output JSON object for this span."""
        self._ensure_mutable()
        validated = _validate_dict(data, "output_data")
        assert validated is not None
        self.record.output_data = validated

    def set_metadata(self, data: dict[str, Any]) -> None:
        """Merge structured metadata entries into this span."""
        self._ensure_mutable()
        validated = _validate_dict(data, "metadata")
        assert validated is not None
        self.record.metadata.update(validated)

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
        """Record an LLM invocation attached directly to this span."""
        self._ensure_mutable()
        resolved_total = (
            input_tokens + output_tokens
            if (
                total_tokens is None
                and isinstance(input_tokens, int)
                and not isinstance(input_tokens, bool)
                and isinstance(output_tokens, int)
                and not isinstance(output_tokens, bool)
                and input_tokens >= 0
                and output_tokens >= 0
            )
            else total_tokens
        )
        call = LLMCallRecord(
            span_id=self.record.span_id,
            provider=provider,
            model_name=model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=resolved_total,
            estimated_cost=estimated_cost,
            latency_ms=latency_ms,
            request_metadata={} if request_metadata is None else dict(request_metadata),
            response_metadata={} if response_metadata is None else dict(response_metadata),
        )
        self._trace._add_llm_call(call)
        return call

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
        """Record a tool invocation attached directly to this span."""
        self._ensure_mutable()
        call = ToolCallRecord(
            span_id=self.record.span_id,
            tool_name=tool_name,
            arguments={} if arguments is None else dict(arguments),
            result=result,
            status=status,
            error_message=error_message,
            latency_ms=latency_ms,
        )
        self._trace._add_tool_call(call)
        return call

    def __enter__(self) -> SpanContext:
        return self.start()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        _tb: TracebackType | None,
    ) -> bool:
        _ = exc_type
        if exc is not None:
            self.finish(status=SpanStatus.FAILED, error=exc)
        else:
            self.finish(status=SpanStatus.COMPLETED)
        return False

    async def __aenter__(self) -> SpanContext:
        return self.start()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        return self.__exit__(exc_type, exc, tb)
