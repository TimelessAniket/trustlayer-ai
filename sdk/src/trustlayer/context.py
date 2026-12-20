"""ContextVar-backed active span stack for nested trace instrumentation."""

from __future__ import annotations

from contextvars import ContextVar, Token

from trustlayer.errors import TrustLayerStateError, TrustLayerValidationError

_ACTIVE_SPAN_STACK: ContextVar[tuple[str, ...]] = ContextVar(
    "trustlayer_active_span_stack",
    default=(),
)


def get_span_stack() -> tuple[str, ...]:
    """Return an immutable snapshot of the active span stack."""
    return _ACTIVE_SPAN_STACK.get()


def get_current_span_id() -> str | None:
    """Return the currently active span ID, or None if no span is active."""
    stack = _ACTIVE_SPAN_STACK.get()
    return stack[-1] if stack else None


def get_parent_span_id() -> str | None:
    """Return the parent of the currently active span ID, or None if absent."""
    stack = _ACTIVE_SPAN_STACK.get()
    return stack[-2] if len(stack) >= 2 else None


def push_span(span_id: str) -> Token[tuple[str, ...]]:
    """Push a span ID onto the active stack and return its restoration token."""
    if not isinstance(span_id, str) or not span_id.strip():
        raise TrustLayerValidationError("span_id must be a non-empty string.")
    cleaned = span_id.strip()
    stack = _ACTIVE_SPAN_STACK.get()
    if cleaned in stack:
        raise TrustLayerStateError(f"Span '{cleaned}' is already active in the current context.")
    return _ACTIVE_SPAN_STACK.set((*stack, cleaned))


def pop_span(token: Token[tuple[str, ...]]) -> None:
    """Restore the active span stack using the token returned by ``push_span``."""
    if not isinstance(token, Token):
        raise TrustLayerStateError("token must be a valid ContextVar Token.")
    try:
        _ACTIVE_SPAN_STACK.reset(token)
    except (ValueError, RuntimeError) as exc:
        raise TrustLayerStateError("Failed to restore span context from token.") from exc
