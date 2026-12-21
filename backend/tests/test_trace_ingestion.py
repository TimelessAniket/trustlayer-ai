import uuid
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_agent_api_key, get_current_user, get_db
from app.db.session import get_engine
from app.main import app
from app.models import Agent, LLMCall, Project, Span, ToolCall, Trace
from app.services.api_key_service import AuthenticatedAgentKey
from tests.auth_helpers import create_test_user, grant_project_role


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    """Isolated PostgreSQL session rolled back completely after each test."""
    engine = get_engine()
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """FastAPI TestClient wired to the isolated PostgreSQL test session.

    Uses a local scoped test key override so this suite stays focused on trace
    payload validation, atomicity, and idempotency. End-to-end API-key
    enforcement is covered without overrides in ``test_agent_api_keys.py``.
    """

    owner = create_test_user(db_session)
    db_session.info["test_owner"] = owner

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    def override_agent_key() -> AuthenticatedAgentKey:
        pid, aid = db_session.info["test_key_scope"]
        return AuthenticatedAgentKey(
            key_id=uuid.uuid4(),
            project_id=pid,
            agent_id=aid,
            key_prefix="tl_test_000000000000",
            pepper_version=1,
            agent_is_active=True,
        )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: owner
    app.dependency_overrides[get_current_agent_api_key] = override_agent_key
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def _seed_project_and_agent(
    db_session: Session,
    *,
    project_name: str = "Ingest Project",
    agent_name: str = "Ingest Agent",
    framework: str = "custom",
) -> tuple[Project, Agent]:
    project = Project(name=project_name)
    db_session.add(project)
    db_session.flush()
    if "test_owner" in db_session.info:
        grant_project_role(db_session, project, db_session.info["test_owner"])
    agent = Agent(project=project, name=agent_name, framework=framework)
    db_session.add(agent)
    db_session.commit()
    db_session.info["test_key_scope"] = (project.id, agent.id)
    return project, agent


def _base_payload(project_id: uuid.UUID, agent_id: uuid.UUID, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "project_id": str(project_id),
        "agent_id": str(agent_id),
        "external_trace_id": "ext-trace-100",
        "status": "completed",
        "input_data": {"query": "Summarize Q4 metrics"},
        "output_data": {"answer": "Revenue increased by 12%."},
        "start_time": "2026-12-20T10:00:00Z",
        "end_time": "2026-12-20T10:00:01.250Z",
        "spans": [
            {
                "span_id": "root",
                "parent_span_id": None,
                "name": "agent_execution",
                "span_type": "agent",
                "status": "completed",
                "metadata": {"framework": "custom", "version": "1.0"},
                "start_time": "2026-12-20T10:00:00Z",
                "end_time": "2026-12-20T10:00:01.250Z",
            },
            {
                "span_id": "llm-1",
                "parent_span_id": "root",
                "name": "plan_step",
                "span_type": "llm",
                "status": "completed",
                "input_data": {"messages": [{"role": "user", "content": "Summarize"}]},
                "output_data": {"content": "Calling report tool"},
                "start_time": "2026-12-20T10:00:00.100Z",
                "end_time": "2026-12-20T10:00:00.700Z",
            },
            {
                "span_id": "tool-1",
                "parent_span_id": "llm-1",
                "name": "fetch_metrics",
                "span_type": "tool",
                "status": "completed",
                "start_time": "2026-12-20T10:00:00.750Z",
                "end_time": "2026-12-20T10:00:01.100Z",
            },
        ],
        "llm_calls": [
            {
                "span_id": "llm-1",
                "provider": "openai",
                "model_name": "gpt-4o-mini",
                "input_tokens": 120,
                "output_tokens": 35,
                "estimated_cost": "0.000185",
                "latency_ms": 590,
                "request_metadata": {"temperature": 0.1},
                "response_metadata": {"finish_reason": "tool_calls"},
            }
        ],
        "tool_calls": [
            {
                "span_id": "tool-1",
                "tool_name": "fetch_q4_metrics",
                "arguments": {"quarter": "Q4"},
                "result": {"growth_pct": 12.0},
                "status": "completed",
                "latency_ms": 340,
            }
        ],
    }
    payload.update(overrides)
    return payload


def test_ingest_complete_trace_and_retrieve_via_get_endpoints(
    client: TestClient,
    db_session: Session,
) -> None:
    project, agent = _seed_project_and_agent(db_session)
    payload = _base_payload(project.id, agent.id)

    res = client.post("/api/v1/traces", json=payload)
    assert res.status_code == 201
    created = res.json()
    trace_id = created["id"]

    assert created["project_id"] == str(project.id)
    assert created["agent_id"] == str(agent.id)
    assert created["external_trace_id"] == "ext-trace-100"
    assert created["status"] == "completed"
    assert created["span_count"] == 3
    assert created["llm_call_count"] == 1
    assert created["tool_call_count"] == 1
    assert set(created["span_id_map"].keys()) == {"root", "llm-1", "tool-1"}

    # Retrieve trace detail
    detail_res = client.get(f"/api/v1/traces/{trace_id}")
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["total_latency_ms"] == 1250
    assert detail["span_count"] == 3
    assert detail["input_data"] == {"query": "Summarize Q4 metrics"}
    assert detail["output_data"] == {"answer": "Revenue increased by 12%."}

    # Retrieve nested spans hierarchy (3 levels deep)
    spans_res = client.get(f"/api/v1/traces/{trace_id}/spans")
    assert spans_res.status_code == 200
    spans_body = spans_res.json()
    assert spans_body["total"] == 3
    assert len(spans_body["items"]) == 1
    root = spans_body["items"][0]
    assert root["id"] == created["span_id_map"]["root"]
    assert root["latency_ms"] == 1250
    assert root["metadata"] == {"framework": "custom", "version": "1.0"}
    child = root["children"][0]
    assert child["id"] == created["span_id_map"]["llm-1"]
    assert child["latency_ms"] == 600
    grandchild = child["children"][0]
    assert grandchild["id"] == created["span_id_map"]["tool-1"]
    assert grandchild["latency_ms"] == 350

    # Retrieve LLM calls (auto-computed total_tokens = 120 + 35 = 155)
    llm_res = client.get(f"/api/v1/traces/{trace_id}/llm-calls")
    assert llm_res.status_code == 200
    assert llm_res.json()["total"] == 1
    llm = llm_res.json()["items"][0]
    assert llm["span_id"] == created["span_id_map"]["llm-1"]
    assert llm["total_tokens"] == 155
    assert llm["estimated_cost"] == "0.000185"

    # Retrieve tool calls
    tool_res = client.get(f"/api/v1/traces/{trace_id}/tool-calls")
    assert tool_res.status_code == 200
    assert tool_res.json()["total"] == 1
    tool = tool_res.json()["items"][0]
    assert tool["span_id"] == created["span_id_map"]["tool-1"]
    assert tool["tool_name"] == "fetch_q4_metrics"
    assert tool["result"] == {"growth_pct": 12.0}


def test_ingest_accepts_children_listed_before_parents(
    client: TestClient,
    db_session: Session,
) -> None:
    project, agent = _seed_project_and_agent(db_session)
    payload = _base_payload(project.id, agent.id, external_trace_id="ext-unordered")
    payload["spans"] = list(reversed(payload["spans"]))

    res = client.post("/api/v1/traces", json=payload)
    assert res.status_code == 201
    spans_res = client.get(f"/api/v1/traces/{res.json()['id']}/spans")
    assert spans_res.status_code == 200
    assert len(spans_res.json()["items"]) == 1
    assert spans_res.json()["items"][0]["children"][0]["children"][0]["name"] == "fetch_metrics"


def test_ingest_missing_project_or_agent_and_mismatch(
    client: TestClient,
    db_session: Session,
) -> None:
    p1, a1 = _seed_project_and_agent(db_session, project_name="P1", agent_name="A1")
    p2, _ = _seed_project_and_agent(db_session, project_name="P2", agent_name="A2")

    # Missing project
    db_session.info["test_key_scope"] = (missing_pid := uuid.uuid4(), a1.id)
    res_missing_project = client.post(
        "/api/v1/traces",
        json=_base_payload(missing_pid, a1.id),
    )
    assert res_missing_project.status_code == 404
    assert res_missing_project.json()["code"] == "not_found"

    # Missing agent
    db_session.info["test_key_scope"] = (p1.id, missing_aid := uuid.uuid4())
    res_missing_agent = client.post(
        "/api/v1/traces",
        json=_base_payload(p1.id, missing_aid),
    )
    assert res_missing_agent.status_code == 404
    assert res_missing_agent.json()["code"] == "not_found"

    # Agent belongs to different project
    db_session.info["test_key_scope"] = (p2.id, a1.id)
    res_mismatch = client.post(
        "/api/v1/traces",
        json=_base_payload(p2.id, a1.id),
    )
    assert res_mismatch.status_code == 422
    assert res_mismatch.json()["code"] == "validation_error"


def test_ingest_span_graph_validation_errors(
    client: TestClient,
    db_session: Session,
) -> None:
    project, agent = _seed_project_and_agent(db_session)

    # Duplicate span_id
    dup_payload = _base_payload(
        project.id,
        agent.id,
        spans=[
            {
                "span_id": "dup",
                "name": "s1",
                "span_type": "agent",
                "start_time": "2026-12-20T10:00:00Z",
            },
            {
                "span_id": "dup",
                "name": "s2",
                "span_type": "custom",
                "start_time": "2026-12-20T10:00:00Z",
            },
        ],
        llm_calls=[],
        tool_calls=[],
    )
    assert client.post("/api/v1/traces", json=dup_payload).status_code == 422

    # Orphan span (unknown parent_span_id)
    orphan_payload = _base_payload(
        project.id,
        agent.id,
        spans=[
            {
                "span_id": "child",
                "parent_span_id": "nonexistent",
                "name": "orphan",
                "span_type": "tool",
                "start_time": "2026-12-20T10:00:00Z",
            }
        ],
        llm_calls=[],
        tool_calls=[],
    )
    assert client.post("/api/v1/traces", json=orphan_payload).status_code == 422

    # Self-parenting span
    self_parent_payload = _base_payload(
        project.id,
        agent.id,
        spans=[
            {
                "span_id": "loop",
                "parent_span_id": "loop",
                "name": "self-loop",
                "span_type": "custom",
                "start_time": "2026-12-20T10:00:00Z",
            }
        ],
        llm_calls=[],
        tool_calls=[],
    )
    assert client.post("/api/v1/traces", json=self_parent_payload).status_code == 422

    # Circular span relationship (A -> B -> A)
    cycle_payload = _base_payload(
        project.id,
        agent.id,
        spans=[
            {
                "span_id": "a",
                "parent_span_id": "b",
                "name": "span-a",
                "span_type": "chain",
                "start_time": "2026-12-20T10:00:00Z",
            },
            {
                "span_id": "b",
                "parent_span_id": "a",
                "name": "span-b",
                "span_type": "chain",
                "start_time": "2026-12-20T10:00:00Z",
            },
        ],
        llm_calls=[],
        tool_calls=[],
    )
    assert client.post("/api/v1/traces", json=cycle_payload).status_code == 422


def test_ingest_timing_duration_and_reference_validation(
    client: TestClient,
    db_session: Session,
) -> None:
    project, agent = _seed_project_and_agent(db_session)

    # Naive timestamp rejected
    naive = _base_payload(project.id, agent.id, start_time="2026-12-20T10:00:00")
    assert client.post("/api/v1/traces", json=naive).status_code == 422

    # Trace end_time before start_time
    bad_trace_time = _base_payload(
        project.id,
        agent.id,
        start_time="2026-12-20T10:01:00Z",
        end_time="2026-12-20T10:00:00Z",
    )
    assert client.post("/api/v1/traces", json=bad_trace_time).status_code == 422

    # Negative latency
    bad_latency = _base_payload(project.id, agent.id, total_latency_ms=-10)
    assert client.post("/api/v1/traces", json=bad_latency).status_code == 422

    # Span end_time before start_time
    bad_span_time = _base_payload(project.id, agent.id, llm_calls=[], tool_calls=[])
    bad_span_time["spans"][0]["end_time"] = "2026-12-20T09:59:59Z"
    assert client.post("/api/v1/traces", json=bad_span_time).status_code == 422

    # LLM call referencing unknown span
    bad_llm_ref = _base_payload(project.id, agent.id)
    bad_llm_ref["llm_calls"][0]["span_id"] = "missing-span"
    assert client.post("/api/v1/traces", json=bad_llm_ref).status_code == 422

    # Tool call referencing unknown span
    bad_tool_ref = _base_payload(project.id, agent.id)
    bad_tool_ref["tool_calls"][0]["span_id"] = "missing-span"
    assert client.post("/api/v1/traces", json=bad_tool_ref).status_code == 422

    # total_tokens < input + output
    bad_tokens = _base_payload(project.id, agent.id)
    bad_tokens["llm_calls"][0]["total_tokens"] = 50
    assert client.post("/api/v1/traces", json=bad_tokens).status_code == 422

    # Invalid float/negative cost
    bad_cost = _base_payload(project.id, agent.id)
    bad_cost["llm_calls"][0]["estimated_cost"] = "-0.001000"
    assert client.post("/api/v1/traces", json=bad_cost).status_code == 422


def test_ingest_duplicate_external_trace_id_returns_409(
    client: TestClient,
    db_session: Session,
) -> None:
    project, agent = _seed_project_and_agent(db_session)
    _, other_agent = _seed_project_and_agent(
        db_session,
        project_name="Other Project",
        agent_name="Other Agent",
    )

    payload = _base_payload(project.id, agent.id, external_trace_id="dup-ext-001")
    db_session.info["test_key_scope"] = (project.id, agent.id)
    first = client.post("/api/v1/traces", json=payload)
    assert first.status_code == 201

    duplicate = client.post("/api/v1/traces", json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "conflict"

    # Null external_trace_id allows multiple independent submissions
    p_null = _base_payload(
        project.id,
        agent.id,
        external_trace_id=None,
        spans=[],
        llm_calls=[],
        tool_calls=[],
    )
    assert client.post("/api/v1/traces", json=p_null).status_code == 201
    assert client.post("/api/v1/traces", json=p_null).status_code == 201

    # Same external_trace_id on a different agent is allowed
    other_payload = _base_payload(
        other_agent.project_id,
        other_agent.id,
        external_trace_id="dup-ext-001",
        spans=[],
        llm_calls=[],
        tool_calls=[],
    )
    db_session.info["test_key_scope"] = (other_agent.project_id, other_agent.id)
    assert client.post("/api/v1/traces", json=other_payload).status_code == 201


def test_ingest_atomic_rollback_on_persistence_failure(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project, agent = _seed_project_and_agent(db_session)
    payload = _base_payload(project.id, agent.id, external_trace_id="rollback-trace")

    original_commit = db_session.commit

    def fail_commit() -> None:
        raise IntegrityError("INSERT INTO llm_calls ...", {}, Exception("forced failure"))

    monkeypatch.setattr(db_session, "commit", fail_commit)
    try:
        res = client.post("/api/v1/traces", json=payload)
    finally:
        monkeypatch.setattr(db_session, "commit", original_commit)

    assert res.status_code == 409
    assert "INSERT INTO" not in res.text
    assert "forced failure" not in res.text

    # Verify zero partial trace, span, LLM call, or tool call rows persisted
    assert db_session.scalar(select(func.count(Trace.id))) == 0
    assert db_session.scalar(select(func.count(Span.id))) == 0
    assert db_session.scalar(select(func.count(LLMCall.id))) == 0
    assert db_session.scalar(select(func.count(ToolCall.id))) == 0
