import asyncio
import contextvars
import uuid

import pytest

from trustlayer.context import (
    get_current_span_id,
    get_parent_span_id,
    get_span_stack,
    pop_span,
    push_span,
)
from trustlayer.errors import TrustLayerStateError, TrustLayerValidationError


def test_empty_initial_context() -> None:
    assert get_span_stack() == ()
    assert get_current_span_id() is None
    assert get_parent_span_id() is None


def test_push_pop_and_nested_parent_relationships() -> None:
    root = str(uuid.uuid4())
    child = str(uuid.uuid4())
    grandchild = str(uuid.uuid4())

    t1 = push_span(root)
    assert get_span_stack() == (root,)
    assert get_current_span_id() == root
    assert get_parent_span_id() is None

    t2 = push_span(child)
    assert get_span_stack() == (root, child)
    assert get_current_span_id() == child
    assert get_parent_span_id() == root

    t3 = push_span(grandchild)
    assert get_span_stack() == (root, child, grandchild)
    assert get_current_span_id() == grandchild
    assert get_parent_span_id() == child

    pop_span(t3)
    assert get_current_span_id() == child
    assert get_parent_span_id() == root

    pop_span(t2)
    assert get_current_span_id() == root
    assert get_parent_span_id() is None

    pop_span(t1)
    assert get_span_stack() == ()
    assert get_current_span_id() is None


def test_duplicate_active_span_and_invalid_inputs_rejected() -> None:
    span_id = str(uuid.uuid4())
    with pytest.raises(TrustLayerValidationError):
        push_span("   ")

    token = push_span(span_id)
    try:
        with pytest.raises(TrustLayerStateError):
            push_span(span_id)
    finally:
        pop_span(token)

    with pytest.raises(TrustLayerStateError):
        pop_span("not-a-token")  # type: ignore[arg-type]


def test_stack_remains_valid_after_exception() -> None:
    root = str(uuid.uuid4())
    child = str(uuid.uuid4())

    t1 = push_span(root)
    try:
        with pytest.raises(RuntimeError, match="boom"):
            t2 = push_span(child)
            try:
                assert get_current_span_id() == child
                raise RuntimeError("boom")
            finally:
                pop_span(t2)

        assert get_current_span_id() == root
        assert get_parent_span_id() is None
    finally:
        pop_span(t1)

    assert get_span_stack() == ()


def test_independent_execution_context_isolation() -> None:
    span_a = str(uuid.uuid4())
    span_b = str(uuid.uuid4())

    def worker(span_id: str) -> tuple[str | None, tuple[str, ...]]:
        token = push_span(span_id)
        try:
            return get_current_span_id(), get_span_stack()
        finally:
            pop_span(token)

    ctx_a = contextvars.copy_context()
    ctx_b = contextvars.copy_context()

    token_main = push_span(span_a)
    try:
        assert ctx_b.run(worker, span_b) == (span_b, (span_b,))
        assert get_current_span_id() == span_a
        assert ctx_a.run(get_span_stack) == ()
    finally:
        pop_span(token_main)

    assert get_span_stack() == ()


def test_async_task_context_isolation() -> None:
    async def run() -> None:
        async def branch(span_id: str, delay: float) -> tuple[str | None, str | None]:
            token = push_span(span_id)
            try:
                await asyncio.sleep(delay)
                return get_current_span_id(), get_parent_span_id()
            finally:
                pop_span(token)

        id1, id2 = str(uuid.uuid4()), str(uuid.uuid4())
        r1, r2 = await asyncio.gather(branch(id1, 0.01), branch(id2, 0.005))
        assert r1 == (id1, None)
        assert r2 == (id2, None)
        assert get_span_stack() == ()

    asyncio.run(run())
