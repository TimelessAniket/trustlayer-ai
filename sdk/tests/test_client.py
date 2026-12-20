import json
import logging
import uuid
from decimal import Decimal

import httpx
import pytest

from trustlayer import (
    SpanType,
    TraceStatus,
    TrustLayer,
    TrustLayerAPIError,
    TrustLayerConflictError,
    TrustLayerStateError,
    TrustLayerTransportError,
)


def _ok_handler(project_id: str, agent_id: str, calls: list[dict]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        span_id_map = {span["span_id"]: str(uuid.uuid4()) for span in body["spans"]}
        return httpx.Response(
            201,
            json={
                "id": str(uuid.uuid4()),
                "project_id": project_id,
                "agent_id": agent_id,
                "external_trace_id": body["external_trace_id"],
                "status": body["status"],
                "span_count": len(body["spans"]),
                "llm_call_count": len(body["llm_calls"]),
                "tool_call_count": len(body["tool_calls"]),
                "span_id_map": span_id_map,
                "created_at": "2026-12-20T10:00:02Z",
            },
        )

    return httpx.MockTransport(handler)


def test_auto_submit_on_normal_exit() -> None:
    project_id, agent_id = str(uuid.uuid4()), str(uuid.uuid4())
    calls: list[dict] = []

    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=project_id,
        agent_id=agent_id,
        transport=_ok_handler(project_id, agent_id, calls),
    ) as client:
        with client.trace(
            external_trace_id="support-run-001",
            input_data={"query": "Where is my order?"},
        ) as trace:
            with trace.span("understand-question", span_type=SpanType.LLM) as span:
                span.record_llm_call(
                    provider="openai",
                    model_name="gpt-4o-mini",
                    input_tokens=50,
                    output_tokens=20,
                    estimated_cost=Decimal("0.000050"),
                )
            trace.set_output({"answer": "Your order is on its way."})

        assert trace.is_submitted is True
        assert trace.result is not None
        assert trace.result.external_trace_id == "support-run-001"
        assert trace.result.span_count == 1
        assert trace.result.llm_call_count == 1
        assert len(calls) == 1

        # Double submission prevented
        with pytest.raises(TrustLayerStateError, match="already been submitted"):
            trace.submit()
        with pytest.raises(TrustLayerStateError, match="already been submitted"):
            trace.discard()


def test_manual_submit_auto_submit_disabled_and_discard() -> None:
    project_id, agent_id = str(uuid.uuid4()), str(uuid.uuid4())
    calls: list[dict] = []

    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=project_id,
        agent_id=agent_id,
        transport=_ok_handler(project_id, agent_id, calls),
    ) as client:
        # auto_submit=False does not send on exit
        with client.trace(external_trace_id="manual-1", auto_submit=False) as trace:
            with trace.span("step", span_type=SpanType.CHAIN):
                pass
        assert trace.is_submitted is False
        assert len(calls) == 0
        receipt = trace.submit()
        assert receipt is not None
        assert trace.is_submitted is True
        assert len(calls) == 1

        # start_trace + manual finish + submit
        t2 = client.start_trace(external_trace_id="manual-2")
        with pytest.raises(TrustLayerStateError, match="unfinished"):
            t2.submit()
        with t2.span("tool", span_type=SpanType.TOOL) as s:
            s.record_tool_call(tool_name="lookup", arguments={"id": 1}, result={"ok": True})
        t2.finish()
        assert t2.submit() is not None
        assert len(calls) == 2

        # Explicit discard cancels submission even when auto_submit=True
        with client.trace(external_trace_id="discarded-1", auto_submit=True) as t3:
            with t3.span("tmp"):
                pass
            t3.discard()
        assert t3.is_discarded is True
        assert t3.is_submitted is False
        assert len(calls) == 2


def test_error_policies_and_no_sensitive_data_in_logs(caplog: pytest.LogCaptureFixture) -> None:
    project_id, agent_id = str(uuid.uuid4()), str(uuid.uuid4())
    secret_prompt = "TOP_SECRET_PROMPT_VALUE_999"
    secret_arg = "SENSITIVE_TOKEN_VALUE_888"

    def fail_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"detail": "Internal error", "code": "database_error"})

    # on_error="log" logs safe warning without payload secrets
    caplog.set_level(logging.WARNING, logger="trustlayer")
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=project_id,
        agent_id=agent_id,
        on_error="log",
        transport=httpx.MockTransport(fail_handler),
    ) as client:
        with client.trace(
            external_trace_id="log-policy-1",
            input_data={"prompt": secret_prompt},
        ) as trace:
            with trace.span("tool", span_type=SpanType.TOOL) as s:
                s.record_tool_call(tool_name="secret_tool", arguments={"token": secret_arg})
        assert trace.is_submitted is False
        assert trace.result is None

    assert "log-policy-1" in caplog.text
    assert secret_prompt not in caplog.text
    assert secret_arg not in caplog.text

    # on_error="ignore" suppresses silently
    caplog.clear()
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=project_id,
        agent_id=agent_id,
        on_error="ignore",
        transport=httpx.MockTransport(fail_handler),
    ) as client:
        with client.trace(external_trace_id="ignore-policy-1") as trace:
            pass
        assert trace.is_submitted is False
    assert caplog.text == ""

    # on_error="raise" propagates API error
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=project_id,
        agent_id=agent_id,
        on_error="raise",
        transport=httpx.MockTransport(fail_handler),
    ) as client:
        with pytest.raises(TrustLayerAPIError) as exc_info:
            with client.trace(external_trace_id="raise-policy-1"):
                pass
        assert exc_info.value.status_code == 500


def test_original_agent_exception_preserved_when_submission_also_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    project_id, agent_id = str(uuid.uuid4()), str(uuid.uuid4())

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    caplog.set_level(logging.WARNING, logger="trustlayer")
    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=project_id,
        agent_id=agent_id,
        on_error="raise",  # Must STILL not shadow the propagating agent exception!
        transport=httpx.MockTransport(timeout_handler),
    ) as client:
        with pytest.raises(ValueError, match="agent blew up"):
            with client.trace(external_trace_id="err-preserve-1") as trace:
                raise ValueError("agent blew up")

    assert trace.status is TraceStatus.FAILED
    assert trace.record.error_message == "ValueError: agent blew up"
    assert trace.is_submitted is False
    assert TrustLayerTransportError.__name__ in caplog.text


def test_conflict_propagates_with_raise_policy() -> None:
    project_id, agent_id = str(uuid.uuid4()), str(uuid.uuid4())

    def conflict_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"detail": "Already exists", "code": "conflict"})

    with TrustLayer(
        api_url="http://localhost:8000",
        project_id=project_id,
        agent_id=agent_id,
        on_error="raise",
        transport=httpx.MockTransport(conflict_handler),
    ) as client:
        with pytest.raises(TrustLayerConflictError):
            with client.trace(external_trace_id="dup-001"):
                pass


def test_closed_client_rejects_new_traces() -> None:
    client = TrustLayer(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        transport=httpx.MockTransport(lambda _r: httpx.Response(201)),
    )
    client.close()
    assert client.is_closed is True
    with pytest.raises(TrustLayerStateError, match="closed"):
        client.trace()
    with pytest.raises(TrustLayerStateError, match="closed"):
        client.start_trace()
