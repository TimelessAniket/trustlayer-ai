"""Sync and async wrappers instrumenting a compiled LangGraph graph without mutating it."""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler, BaseCallbackManager
from trustlayer import (
    AsyncHTTPTransport,
    AsyncTrustLayer,
    HTTPTransport,
    IngestionReceipt,
    TrustLayer,
    TrustLayerAPIError,
    TrustLayerError,
    TrustLayerValidationError,
)

from trustlayer_langgraph.async_callback import AsyncTrustLayerCallbackHandler
from trustlayer_langgraph.callback import TrustLayerCallbackHandler
from trustlayer_langgraph.redaction import RedactionConfig

logger = logging.getLogger("trustlayer_langgraph")


def _merge_config(
    config: dict[str, Any] | None,
    handler: BaseCallbackHandler,
) -> dict[str, Any]:
    """Return a shallow copy of ``config`` with ``handler`` appended to callbacks."""
    merged: dict[str, Any] = dict(config) if config is not None else {}
    existing = merged.get("callbacks")
    if existing is None:
        merged["callbacks"] = [handler]
    elif isinstance(existing, (list, tuple)):
        merged["callbacks"] = [*existing, handler]
    elif isinstance(existing, BaseCallbackManager):
        copied = existing.copy()
        copied.add_handler(handler, inherit=True)
        merged["callbacks"] = copied
    else:
        raise TrustLayerValidationError(
            "config['callbacks'] must be None, a list/tuple of handlers, or a CallbackManager."
        )
    return merged


def _extract_external_trace_id(
    default_id: str | None,
    config: dict[str, Any] | None,
) -> str | None:
    if default_id is not None:
        return default_id
    if isinstance(config, dict):
        meta = config.get("metadata")
        if isinstance(meta, dict):
            candidate = meta.get("trustlayer_external_trace_id")
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()[:255]
    return None


class InstrumentedGraph:
    """Thin wrapper around a compiled LangGraph graph with sync/async & streaming capture.

    Supports ``invoke()``, ``ainvoke()``, ``stream()``, ``astream()``, and
    ``astream_events()`` without mutating the underlying graph or buffering
    streamed chunks/events in memory.
    """

    def __init__(
        self,
        graph: Any,
        client: TrustLayer | AsyncTrustLayer,
        *,
        redaction_config: RedactionConfig | None = None,
        capture_internal_chains: bool = False,
        transport: HTTPTransport | None = None,
        async_transport: AsyncHTTPTransport | None = None,
        external_trace_id: str | None = None,
        root_span_name: str | None = None,
    ) -> None:
        if not isinstance(client, (TrustLayer, AsyncTrustLayer)):
            raise TrustLayerValidationError(
                "client must be a TrustLayer or AsyncTrustLayer instance."
            )
        if transport is not None and not isinstance(transport, HTTPTransport):
            raise TrustLayerValidationError("transport must be an HTTPTransport instance or None.")
        if async_transport is not None and not isinstance(async_transport, AsyncHTTPTransport):
            raise TrustLayerValidationError(
                "async_transport must be an AsyncHTTPTransport instance or None."
            )
        if isinstance(client, TrustLayer) and (
            not hasattr(graph, "invoke") or not callable(graph.invoke)
        ):
            raise TrustLayerValidationError("graph must expose a callable invoke() method.")
        if isinstance(client, AsyncTrustLayer) and (
            not hasattr(graph, "ainvoke") or not callable(graph.ainvoke)
        ):
            raise TrustLayerValidationError("graph must expose a callable ainvoke() method.")

        self._graph = graph
        self._client = client
        self._redaction_config = (
            RedactionConfig() if redaction_config is None else redaction_config
        )
        self._capture_internal_chains = bool(capture_internal_chains)
        self._transport = transport
        self._async_transport = async_transport
        self._external_trace_id = external_trace_id
        self._root_span_name = root_span_name

    def _log_submission_failure(
        self,
        external_trace_id: str | None,
        exc: TrustLayerError,
    ) -> None:
        status = exc.status_code if isinstance(exc, TrustLayerAPIError) else None
        logger.warning(
            "TrustLayer LangGraph trace submission failed "
            "(external_trace_id=%s, error_type=%s, status_code=%s)",
            external_trace_id,
            type(exc).__name__,
            status,
        )

    def _handle_submission_error(
        self,
        external_trace_id: str | None,
        exc: TrustLayerError,
        *,
        suppress_errors: bool,
    ) -> None:
        policy = self._client.config.on_error
        if suppress_errors:
            if policy != "ignore":
                self._log_submission_failure(external_trace_id, exc)
            return
        if policy == "raise":
            raise exc
        if policy == "log":
            self._log_submission_failure(external_trace_id, exc)

    def _submit(
        self,
        handler: TrustLayerCallbackHandler,
        *,
        suppress_errors: bool,
    ) -> IngestionReceipt | None:
        payload = handler.build_payload()
        ext_id = handler.trace_record.external_trace_id if handler.trace_record else None
        owns_transport = self._transport is None
        transport = (
            HTTPTransport(self._client.config)
            if self._transport is None
            else self._transport
        )
        try:
            return transport.submit_trace(payload)
        except TrustLayerError as exc:
            self._handle_submission_error(ext_id, exc, suppress_errors=suppress_errors)
            return None
        finally:
            if owns_transport:
                transport.close()

    async def _asubmit(
        self,
        handler: AsyncTrustLayerCallbackHandler,
        *,
        suppress_errors: bool,
    ) -> IngestionReceipt | None:
        payload = handler.build_payload()
        ext_id = handler.trace_record.external_trace_id if handler.trace_record else None
        owns_transport = self._async_transport is None
        transport = (
            AsyncHTTPTransport(self._client.config)
            if self._async_transport is None
            else self._async_transport
        )
        try:
            return await transport.submit_trace(payload)
        except TrustLayerError as exc:
            self._handle_submission_error(ext_id, exc, suppress_errors=suppress_errors)
            return None
        finally:
            if owns_transport:
                await transport.close()

    def invoke(
        self,
        input: Any,
        config: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> Any:
        """Execute the wrapped graph synchronously and submit its execution trace."""
        if not isinstance(self._client, TrustLayer) and self._transport is None:
            raise TrustLayerValidationError(
                "Synchronous invoke() requires a TrustLayer client or explicit HTTPTransport."
            )
        if not hasattr(self._graph, "invoke") or not callable(self._graph.invoke):
            raise TrustLayerValidationError("graph must expose a callable invoke() method.")

        handler = TrustLayerCallbackHandler(
            self._client.config,
            redaction_config=self._redaction_config,
            capture_internal_chains=self._capture_internal_chains,
            external_trace_id=_extract_external_trace_id(self._external_trace_id, config),
            root_span_name=self._root_span_name,
        )
        merged_config = _merge_config(config, handler)

        try:
            result = self._graph.invoke(input, config=merged_config, **kwargs)
        except BaseException as exc:
            handler.finalize(error=exc)
            try:
                self._submit(handler, suppress_errors=True)
            except TrustLayerError as sub_exc:
                if self._client.config.on_error != "ignore":
                    ext_id = (
                        handler.trace_record.external_trace_id if handler.trace_record else None
                    )
                    self._log_submission_failure(ext_id, sub_exc)
            raise

        handler.finalize(output_data=result)
        self._submit(handler, suppress_errors=False)
        return result

    async def ainvoke(
        self,
        input: Any,
        config: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> Any:
        """Execute the wrapped graph asynchronously and submit its trace without blocking."""
        if not isinstance(self._client, AsyncTrustLayer) and self._async_transport is None:
            raise TrustLayerValidationError(
                "Asynchronous ainvoke() requires an AsyncTrustLayer client or "
                "explicit AsyncHTTPTransport."
            )
        if not hasattr(self._graph, "ainvoke") or not callable(self._graph.ainvoke):
            raise TrustLayerValidationError("graph must expose a callable ainvoke() method.")

        handler = AsyncTrustLayerCallbackHandler(
            self._client.config,
            redaction_config=self._redaction_config,
            capture_internal_chains=self._capture_internal_chains,
            external_trace_id=_extract_external_trace_id(self._external_trace_id, config),
            root_span_name=self._root_span_name,
        )
        merged_config = _merge_config(config, handler)

        try:
            result = await self._graph.ainvoke(input, config=merged_config, **kwargs)
        except asyncio.CancelledError as exc:
            handler.finalize(error=exc)
            raise
        except BaseException as exc:
            handler.finalize(error=exc)
            try:
                await self._asubmit(handler, suppress_errors=True)
            except TrustLayerError as sub_exc:
                if self._client.config.on_error != "ignore":
                    ext_id = (
                        handler.trace_record.external_trace_id if handler.trace_record else None
                    )
                    self._log_submission_failure(ext_id, sub_exc)
            raise

        handler.finalize(output_data=result)
        await self._asubmit(handler, suppress_errors=False)
        return result

    def _safe_log_sub_error(
        self,
        handler: TrustLayerCallbackHandler | AsyncTrustLayerCallbackHandler,
        exc: TrustLayerError,
    ) -> None:
        if self._client.config.on_error != "ignore":
            ext_id = handler.trace_record.external_trace_id if handler.trace_record else None
            self._log_submission_failure(ext_id, exc)

    def _stream_iter(
        self,
        input: Any,
        config: dict[str, Any] | None,
        **kwargs: Any,
    ) -> Iterator[Any]:
        handler = TrustLayerCallbackHandler(
            self._client.config,
            redaction_config=self._redaction_config,
            capture_internal_chains=self._capture_internal_chains,
            external_trace_id=_extract_external_trace_id(self._external_trace_id, config),
            root_span_name=self._root_span_name,
        )
        merged_config = _merge_config(config, handler)
        iterator: Any = None
        started = False
        completed = False
        failed = False
        submitted = False

        def submit_once(*, suppress_errors: bool) -> None:
            nonlocal submitted
            if submitted:
                return
            submitted = True
            try:
                self._submit(handler, suppress_errors=suppress_errors)
            except TrustLayerError as sub_exc:
                if suppress_errors:
                    self._safe_log_sub_error(handler, sub_exc)
                else:
                    raise

        try:
            iterator = self._graph.stream(input, config=merged_config, **kwargs)
            started = True
            yield from iterator
            completed = True
        except GeneratorExit:
            raise
        except BaseException as exc:
            failed = True
            handler.finalize(error=exc)
            submit_once(suppress_errors=True)
            raise
        finally:
            if not completed and not failed:
                if iterator is not None and hasattr(iterator, "close"):
                    try:
                        iterator.close()
                    except BaseException:
                        pass
                handler.finalize(interrupted_reason="consumer closed stream before completion")
                if started:
                    submit_once(suppress_errors=True)
            elif completed:
                handler.finalize()
                submit_once(suppress_errors=False)

    def stream(
        self,
        input: Any,
        config: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> Iterator[Any]:
        """Stream graph outputs synchronously without buffering and submit one trace on exit."""
        if not isinstance(self._client, TrustLayer) and self._transport is None:
            raise TrustLayerValidationError(
                "Synchronous stream() requires a TrustLayer client or explicit HTTPTransport."
            )
        if not hasattr(self._graph, "stream") or not callable(self._graph.stream):
            raise TrustLayerValidationError("graph must expose a callable stream() method.")
        return self._stream_iter(input, config, **kwargs)

    async def _run_async_stream(
        self,
        create_iterator: Callable[[dict[str, Any]], Any],
        config: dict[str, Any] | None,
    ) -> AsyncIterator[Any]:
        handler = AsyncTrustLayerCallbackHandler(
            self._client.config,
            redaction_config=self._redaction_config,
            capture_internal_chains=self._capture_internal_chains,
            external_trace_id=_extract_external_trace_id(self._external_trace_id, config),
            root_span_name=self._root_span_name,
        )
        merged_config = _merge_config(config, handler)
        iterator: Any = None
        started = False
        completed = False
        failed = False
        cancelled = False
        submitted = False

        async def submit_once(*, suppress_errors: bool) -> None:
            nonlocal submitted
            if submitted:
                return
            submitted = True
            try:
                await self._asubmit(handler, suppress_errors=suppress_errors)
            except TrustLayerError as sub_exc:
                if suppress_errors:
                    self._safe_log_sub_error(handler, sub_exc)
                else:
                    raise

        try:
            candidate = create_iterator(merged_config)
            if inspect.iscoroutine(candidate):
                candidate = await candidate
            iterator = candidate
            started = True
            async for item in iterator:
                yield item
            completed = True
        except GeneratorExit:
            raise
        except asyncio.CancelledError as exc:
            cancelled = True
            handler.finalize(error=exc, interrupted_reason="task cancelled")
            raise
        except BaseException as exc:
            failed = True
            handler.finalize(error=exc)
            await submit_once(suppress_errors=True)
            raise
        finally:
            if cancelled:
                if iterator is not None and hasattr(iterator, "aclose"):
                    try:
                        await iterator.aclose()
                    except BaseException:
                        pass
            elif not completed and not failed:
                if iterator is not None and hasattr(iterator, "aclose"):
                    try:
                        await iterator.aclose()
                    except BaseException:
                        pass
                handler.finalize(interrupted_reason="consumer closed stream before completion")
                if started:
                    await submit_once(suppress_errors=True)
            elif completed:
                handler.finalize()
                await submit_once(suppress_errors=False)

    def astream(
        self,
        input: Any,
        config: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[Any]:
        """Stream graph outputs asynchronously without buffering and submit one trace on exit."""
        if not isinstance(self._client, AsyncTrustLayer) and self._async_transport is None:
            raise TrustLayerValidationError(
                "Asynchronous astream() requires an AsyncTrustLayer client or "
                "explicit AsyncHTTPTransport."
            )
        if not hasattr(self._graph, "astream") or not callable(self._graph.astream):
            raise TrustLayerValidationError("graph must expose a callable astream() method.")
        return self._run_async_stream(
            lambda merged: self._graph.astream(input, config=merged, **kwargs),
            config,
        )

    def astream_events(
        self,
        input: Any,
        config: dict[str, Any] | None = None,
        *,
        version: str = "v2",
        **kwargs: Any,
    ) -> AsyncIterator[Any]:
        """Stream LangChain/LangGraph events asynchronously and submit one trace via callbacks.

        Relies on the attached ``AsyncTrustLayerCallbackHandler`` for span and
        LLM/tool call recording so yielded events are never double-counted.
        """
        if not isinstance(self._client, AsyncTrustLayer) and self._async_transport is None:
            raise TrustLayerValidationError(
                "Asynchronous astream_events() requires an AsyncTrustLayer client or "
                "explicit AsyncHTTPTransport."
            )
        if not hasattr(self._graph, "astream_events") or not callable(
            self._graph.astream_events
        ):
            raise TrustLayerValidationError(
                "graph must expose a callable astream_events() method."
            )
        return self._run_async_stream(
            lambda merged: self._graph.astream_events(
                input,
                config=merged,
                version=version,
                **kwargs,
            ),
            config,
        )


def instrument_graph(
    graph: Any,
    client: TrustLayer | AsyncTrustLayer,
    *,
    redaction_config: RedactionConfig | None = None,
    capture_internal_chains: bool = False,
    transport: HTTPTransport | None = None,
    async_transport: AsyncHTTPTransport | None = None,
    external_trace_id: str | None = None,
    root_span_name: str | None = None,
) -> InstrumentedGraph:
    """Wrap a compiled LangGraph graph with sync/async TrustLayer trace instrumentation."""
    return InstrumentedGraph(
        graph,
        client,
        redaction_config=redaction_config,
        capture_internal_chains=capture_internal_chains,
        transport=transport,
        async_transport=async_transport,
        external_trace_id=external_trace_id,
        root_span_name=root_span_name,
    )
