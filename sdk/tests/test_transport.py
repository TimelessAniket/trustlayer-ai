import json
import uuid
from decimal import Decimal

import httpx
import pytest

from trustlayer import (
    HTTPTransport,
    SDKConfig,
    SpanType,
    TraceContext,
    TraceStatus,
    TrustLayerAPIError,
    TrustLayerConflictError,
    TrustLayerStateError,
    TrustLayerTransportError,
)


def _make_config() -> SDKConfig:
    return SDKConfig(
        api_url="http://localhost:8000",
        project_id=str(uuid.uuid4()),
        agent_id=str(uuid.uuid4()),
        timeout=5.0,
    )


def _make_payload(cfg: SDKConfig) -> tuple[dict, str]:
    with TraceContext(cfg, external_trace_id="transport-001") as trace:
        with trace.span("root", SpanType.LLM) as span:
            span.record_llm_call(
                provider="openai",
                model_name="gpt-4o-mini",
                input_tokens=10,
                output_tokens=5,
                estimated_cost=Decimal("0.000010"),
            )
            client_span_id = span.span_id
    return trace.to_payload(), client_span_id


def test_submit_trace_success_parses_receipt_and_span_map() -> None:
    cfg = _make_config()
    payload, client_span_id = _make_payload(cfg)
    persisted_trace_id = str(uuid.uuid4())
    persisted_span_id = str(uuid.uuid4())
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["json"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            201,
            json={
                "id": persisted_trace_id,
                "project_id": cfg.project_id,
                "agent_id": cfg.agent_id,
                "external_trace_id": "transport-001",
                "status": "completed",
                "span_count": 1,
                "llm_call_count": 1,
                "tool_call_count": 0,
                "span_id_map": {client_span_id: persisted_span_id},
                "created_at": "2026-12-20T10:00:02Z",
            },
        )

    with HTTPTransport(cfg, transport=httpx.MockTransport(handler)) as transport:
        receipt = transport.submit_trace(payload)

    assert captured["method"] == "POST"
    assert captured["url"] == "http://localhost:8000/api/v1/traces"
    assert captured["json"]["llm_calls"][0]["estimated_cost"] == "0.000010"
    assert receipt.id == persisted_trace_id
    assert receipt.status is TraceStatus.COMPLETED
    assert receipt.span_id_map == {client_span_id: persisted_span_id}


def test_http_error_status_mapping() -> None:
    cfg = _make_config()
    payload, _ = _make_payload(cfg)

    def make_transport(status: int, body: object) -> HTTPTransport:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(status, json=body)

        return HTTPTransport(cfg, transport=httpx.MockTransport(handler))

    with make_transport(404, {"detail": "Project not found.", "code": "not_found"}) as t:
        with pytest.raises(TrustLayerAPIError) as exc_info:
            t.submit_trace(payload)
        assert exc_info.value.status_code == 404
        assert exc_info.value.code == "not_found"

    with make_transport(409, {"detail": "Duplicate trace.", "code": "conflict"}) as t:
        with pytest.raises(TrustLayerConflictError) as exc_info_409:
            t.submit_trace(payload)
        assert exc_info_409.value.status_code == 409
        assert exc_info_409.value.code == "conflict"

    with make_transport(
        422,
        {
            "detail": [
                {
                    "loc": ["body", "spans", 0, "name"],
                    "msg": "Field required",
                    "input": {"secret": "should-not-leak"},
                }
            ]
        },
    ) as t:
        with pytest.raises(TrustLayerAPIError) as exc_info_422:
            t.submit_trace(payload)
        assert exc_info_422.value.status_code == 422
        assert "body.spans.0.name: Field required" in exc_info_422.value.detail
        assert "should-not-leak" not in str(exc_info_422.value)

    with make_transport(
        500,
        {"detail": "A database error occurred.", "code": "database_error"},
    ) as t:
        with pytest.raises(TrustLayerAPIError) as exc_info_500:
            t.submit_trace(payload)
        assert exc_info_500.value.status_code == 500


def test_timeout_and_connection_errors() -> None:
    cfg = _make_config()
    payload, _ = _make_payload(cfg)

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with HTTPTransport(cfg, transport=httpx.MockTransport(timeout_handler)) as t:
        with pytest.raises(TrustLayerTransportError, match="timed out"):
            t.submit_trace(payload)

    def conn_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with HTTPTransport(cfg, transport=httpx.MockTransport(conn_handler)) as t:
        with pytest.raises(TrustLayerTransportError, match="ConnectError"):
            t.submit_trace(payload)


def test_invalid_response_body_raises_api_error() -> None:
    cfg = _make_config()
    payload, _ = _make_payload(cfg)

    def bad_json(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(201, content=b"not-json")

    with HTTPTransport(cfg, transport=httpx.MockTransport(bad_json)) as t:
        with pytest.raises(TrustLayerAPIError) as exc_info:
            t.submit_trace(payload)
        assert exc_info.value.code == "invalid_response"

    def missing_fields(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(201, json={"id": "bad"})

    with HTTPTransport(cfg, transport=httpx.MockTransport(missing_fields)) as t:
        with pytest.raises(TrustLayerAPIError) as exc_info2:
            t.submit_trace(payload)
        assert exc_info2.value.code == "invalid_response"


def test_transport_rejects_requests_after_close() -> None:
    cfg = _make_config()
    payload, _ = _make_payload(cfg)
    transport = HTTPTransport(cfg, transport=httpx.MockTransport(lambda _r: httpx.Response(201)))
    transport.close()
    assert transport.is_closed is True
    with pytest.raises(TrustLayerStateError, match="closed"):
        transport.submit_trace(payload)
