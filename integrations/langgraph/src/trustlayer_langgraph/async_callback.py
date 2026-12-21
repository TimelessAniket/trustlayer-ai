"""Asynchronous LangChain/LangGraph callback handler delegating to shared sync state."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from langchain_core.callbacks import AsyncCallbackHandler
from trustlayer import (
    LLMCallRecord,
    SDKConfig,
    SpanRecord,
    ToolCallRecord,
    TraceRecord,
)

from trustlayer_langgraph.callback import TrustLayerCallbackHandler
from trustlayer_langgraph.redaction import RedactionConfig


class AsyncTrustLayerCallbackHandler(AsyncCallbackHandler):
    """Async callback handler delegating all in-memory state to ``TrustLayerCallbackHandler``.

    Performs zero blocking I/O and maintains isolated per-invocation state.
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
        self._delegate = TrustLayerCallbackHandler(
            config,
            redaction_config=redaction_config,
            capture_internal_chains=capture_internal_chains,
            external_trace_id=external_trace_id,
            root_span_name=root_span_name,
        )

    @property
    def trace_record(self) -> TraceRecord | None:
        return self._delegate.trace_record

    @property
    def spans(self) -> list[SpanRecord]:
        return self._delegate.spans

    @property
    def llm_calls(self) -> list[LLMCallRecord]:
        return self._delegate.llm_calls

    @property
    def tool_calls(self) -> list[ToolCallRecord]:
        return self._delegate.tool_calls

    @property
    def is_finished(self) -> bool:
        return self._delegate.is_finished

    async def on_chain_start(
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
        self._delegate.on_chain_start(
            serialized,
            inputs,
            run_id=run_id,
            parent_run_id=parent_run_id,
            tags=tags,
            metadata=metadata,
            **kwargs,
        )

    async def on_chain_end(
        self,
        outputs: dict[str, Any],
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        self._delegate.on_chain_end(
            outputs,
            run_id=run_id,
            parent_run_id=parent_run_id,
            **kwargs,
        )

    async def on_chain_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        self._delegate.on_chain_error(
            error,
            run_id=run_id,
            parent_run_id=parent_run_id,
            **kwargs,
        )

    async def on_chat_model_start(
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
        self._delegate.on_chat_model_start(
            serialized,
            messages,
            run_id=run_id,
            parent_run_id=parent_run_id,
            tags=tags,
            metadata=metadata,
            **kwargs,
        )

    async def on_llm_start(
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
        self._delegate.on_llm_start(
            serialized,
            prompts,
            run_id=run_id,
            parent_run_id=parent_run_id,
            tags=tags,
            metadata=metadata,
            **kwargs,
        )

    async def on_llm_end(
        self,
        response: Any,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        self._delegate.on_llm_end(
            response,
            run_id=run_id,
            parent_run_id=parent_run_id,
            tags=tags,
            **kwargs,
        )

    async def on_llm_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        tags: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        self._delegate.on_llm_error(
            error,
            run_id=run_id,
            parent_run_id=parent_run_id,
            tags=tags,
            **kwargs,
        )

    async def on_tool_start(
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
        self._delegate.on_tool_start(
            serialized,
            input_str,
            run_id=run_id,
            parent_run_id=parent_run_id,
            tags=tags,
            metadata=metadata,
            inputs=inputs,
            **kwargs,
        )

    async def on_tool_end(
        self,
        output: Any,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        self._delegate.on_tool_end(
            output,
            run_id=run_id,
            parent_run_id=parent_run_id,
            **kwargs,
        )

    async def on_tool_error(
        self,
        error: BaseException,
        *,
        run_id: UUID,
        parent_run_id: UUID | None = None,
        **kwargs: Any,
    ) -> None:
        self._delegate.on_tool_error(
            error,
            run_id=run_id,
            parent_run_id=parent_run_id,
            **kwargs,
        )

    def finalize(
        self,
        *,
        error: BaseException | None = None,
        output_data: Any = None,
        interrupted_reason: str | None = None,
    ) -> TraceRecord:
        """Finalize any remaining open spans and the root trace record."""
        return self._delegate.finalize(
            error=error,
            output_data=output_data,
            interrupted_reason=interrupted_reason,
        )

    def build_payload(self) -> dict[str, Any]:
        """Serialize the finalized trace into the Phase 3A ingestion JSON payload."""
        return self._delegate.build_payload()
