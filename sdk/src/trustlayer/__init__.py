"""Standalone, framework-independent Python SDK for TrustLayer AI."""

from trustlayer.async_client import AsyncTrustLayer
from trustlayer.async_transport import AsyncHTTPTransport
from trustlayer.client import TrustLayer
from trustlayer.config import ErrorPolicy, SDKConfig
from trustlayer.errors import (
    TrustLayerAPIError,
    TrustLayerConflictError,
    TrustLayerError,
    TrustLayerStateError,
    TrustLayerTransportError,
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
)
from trustlayer.serializer import (
    MAX_LLM_CALLS_PER_TRACE,
    MAX_SPAN_DEPTH,
    MAX_SPANS_PER_TRACE,
    MAX_TOOL_CALLS_PER_TRACE,
    serialize_trace,
)
from trustlayer.span import SpanContext
from trustlayer.trace import TraceContext
from trustlayer.transport import HTTPTransport

__version__ = "0.1.0"

__all__ = [
    "AsyncHTTPTransport",
    "AsyncTrustLayer",
    "ErrorPolicy",
    "HTTPTransport",
    "IngestionReceipt",
    "LLMCallRecord",
    "MAX_LLM_CALLS_PER_TRACE",
    "MAX_SPAN_DEPTH",
    "MAX_SPANS_PER_TRACE",
    "MAX_TOOL_CALLS_PER_TRACE",
    "SDKConfig",
    "SpanContext",
    "SpanRecord",
    "SpanStatus",
    "SpanType",
    "ToolCallRecord",
    "ToolCallStatus",
    "TraceContext",
    "TraceRecord",
    "TraceStatus",
    "TrustLayer",
    "TrustLayerAPIError",
    "TrustLayerConflictError",
    "TrustLayerError",
    "TrustLayerStateError",
    "TrustLayerTransportError",
    "TrustLayerValidationError",
    "__version__",
    "serialize_trace",
]
