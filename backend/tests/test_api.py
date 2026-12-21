import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.db.session import get_engine
from app.main import app
from app.models import (
    Agent,
    EvaluationResult,
    EvaluationRun,
    EvaluationRunStatus,
    LLMCall,
    Project,
    Span,
    SpanStatus,
    SpanType,
    ToolCall,
    ToolCallStatus,
    Trace,
    TraceStatus,
)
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
    """FastAPI TestClient wired to the isolated PostgreSQL test session."""
    owner = create_test_user(db_session)
    db_session.info["test_owner"] = owner

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: owner
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


def test_projects_crud_pagination_and_validation(client: TestClient) -> None:
    # Create two projects
    res1 = client.post(
        "/api/v1/projects",
        json={"name": "  Alpha Workspace  ", "description": "  Primary workspace  "},
    )
    assert res1.status_code == 201
    p1 = res1.json()
    assert p1["name"] == "Alpha Workspace"
    assert p1["description"] == "Primary workspace"
    uuid.UUID(p1["id"])

    res2 = client.post("/api/v1/projects", json={"name": "Beta Workspace"})
    assert res2.status_code == 201
    p2 = res2.json()
    assert p2["description"] is None

    # Invalid create payloads
    assert client.post("/api/v1/projects", json={"name": "   "}).status_code == 422
    assert client.post("/api/v1/projects", json={"name": ""}).status_code == 422
    assert (
        client.post(
            "/api/v1/projects",
            json={"name": "Extra", "id": str(uuid.uuid4())},
        ).status_code
        == 422
    )

    # Pagination
    list_res = client.get("/api/v1/projects?limit=1&offset=0")
    assert list_res.status_code == 200
    body = list_res.json()
    assert body["total"] == 2
    assert body["limit"] == 1
    assert body["offset"] == 0
    assert len(body["items"]) == 1

    # Retrieve, invalid UUID, nonexistent UUID
    assert client.get(f"/api/v1/projects/{p1['id']}").status_code == 200
    assert client.get("/api/v1/projects/not-a-uuid").status_code == 422
    missing = client.get(f"/api/v1/projects/{uuid.uuid4()}")
    assert missing.status_code == 404
    assert missing.json()["code"] == "not_found"

    # Update & validation
    upd = client.patch(
        f"/api/v1/projects/{p1['id']}",
        json={"name": "Alpha Renamed", "description": "   "},
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "Alpha Renamed"
    assert upd.json()["description"] is None

    assert (
        client.patch(f"/api/v1/projects/{p1['id']}", json={"name": None}).status_code == 422
    )
    assert (
        client.patch(f"/api/v1/projects/{p1['id']}", json={"name": "   "}).status_code == 422
    )
    assert (
        client.patch(
            f"/api/v1/projects/{p1['id']}",
            json={"id": str(uuid.uuid4())},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/api/v1/projects/{uuid.uuid4()}",
            json={"name": "Missing"},
        ).status_code
        == 404
    )

    # Delete
    assert client.delete(f"/api/v1/projects/{p2['id']}").status_code == 204
    assert client.get(f"/api/v1/projects/{p2['id']}").status_code == 404
    assert client.delete(f"/api/v1/projects/{p2['id']}").status_code == 404


def test_agents_registry_filtering_status_and_validation(client: TestClient) -> None:
    project_id = client.post("/api/v1/projects", json={"name": "Agents Project"}).json()["id"]
    other_project_id = uuid.uuid4()

    # Nonexistent project
    assert (
        client.post(
            f"/api/v1/projects/{other_project_id}/agents",
            json={"name": "Ghost"},
        ).status_code
        == 404
    )
    assert client.get(f"/api/v1/projects/{other_project_id}/agents").status_code == 404

    # Register agents including future framework identifier
    a1_res = client.post(
        f"/api/v1/projects/{project_id}/agents",
        json={
            "name": "Planner Bot",
            "framework": "LangGraph",
            "configuration": {"model_tier": "standard", "max_steps": 5},
        },
    )
    assert a1_res.status_code == 201
    a1 = a1_res.json()
    assert a1["framework"] == "langgraph"
    assert a1["configuration"] == {"model_tier": "standard", "max_steps": 5}
    assert a1["is_active"] is True

    a2_res = client.post(
        f"/api/v1/projects/{project_id}/agents",
        json={
            "name": "Research Worker",
            "framework": "crew_ai-2",
            "is_active": False,
            "configuration": {"timeout_s": 30},
        },
    )
    assert a2_res.status_code == 201
    a2 = a2_res.json()
    assert a2["framework"] == "crew_ai-2"
    assert a2["is_active"] is False

    # Invalid payloads
    assert (
        client.post(
            f"/api/v1/projects/{project_id}/agents",
            json={"name": "Bad FW", "framework": "123 invalid!"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/projects/{project_id}/agents",
            json={"name": "Bad Config", "configuration": ["not-a-dict"]},
        ).status_code
        == 422
    )

    # List endpoint omits heavy JSONB configuration and supports filtering
    list_all = client.get(f"/api/v1/projects/{project_id}/agents")
    assert list_all.status_code == 200
    assert list_all.json()["total"] == 2
    assert "configuration" not in list_all.json()["items"][0]

    fw_filtered = client.get(
        f"/api/v1/projects/{project_id}/agents?framework=langgraph&is_active=true"
    )
    assert fw_filtered.status_code == 200
    assert fw_filtered.json()["total"] == 1
    assert fw_filtered.json()["items"][0]["id"] == a1["id"]

    search_filtered = client.get(f"/api/v1/projects/{project_id}/agents?search=research")
    assert search_filtered.status_code == 200
    assert [i["id"] for i in search_filtered.json()["items"]] == [a2["id"]]

    # Detail includes configuration
    detail = client.get(f"/api/v1/agents/{a1['id']}")
    assert detail.status_code == 200
    assert detail.json()["configuration"] == {"model_tier": "standard", "max_steps": 5}

    # Immutable field rejected
    assert (
        client.patch(
            f"/api/v1/agents/{a1['id']}",
            json={"project_id": str(uuid.uuid4())},
        ).status_code
        == 422
    )
    assert (
        client.patch(f"/api/v1/agents/{a1['id']}", json={"configuration": None}).status_code
        == 422
    )

    # Update mutable fields and toggle status
    upd = client.patch(
        f"/api/v1/agents/{a1['id']}",
        json={"name": "Planner v2", "framework": "other", "configuration": {"max_steps": 8}},
    )
    assert upd.status_code == 200
    assert upd.json()["name"] == "Planner v2"
    assert upd.json()["framework"] == "other"
    assert upd.json()["configuration"] == {"max_steps": 8}

    status_res = client.patch(
        f"/api/v1/agents/{a1['id']}/status",
        json={"is_active": False},
    )
    assert status_res.status_code == 200
    assert status_res.json()["is_active"] is False

    # Delete and 404 checks
    assert client.delete(f"/api/v1/agents/{a2['id']}").status_code == 204
    assert client.get(f"/api/v1/agents/{a2['id']}").status_code == 404
    assert client.delete(f"/api/v1/agents/{uuid.uuid4()}").status_code == 404


def test_trace_retrieval_filtering_and_nested_spans(
    client: TestClient,
    db_session: Session,
) -> None:
    base_time = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    p1 = Project(name="Obs Project 1")
    p2 = Project(name="Obs Project 2")
    db_session.add_all([p1, p2])
    db_session.flush()
    owner = db_session.info["test_owner"]
    grant_project_role(db_session, p1, owner)
    grant_project_role(db_session, p2, owner)
    a1 = Agent(project=p1, name="Agent 1", framework="langgraph")
    a2 = Agent(project=p2, name="Agent 2", framework="custom")

    t1 = Trace(
        agent=a1,
        external_trace_id="ext-1",
        status=TraceStatus.COMPLETED.value,
        input_data={"prompt": "Hello"},
        output_data={"reply": "Hi"},
        start_time=base_time,
        end_time=base_time + timedelta(milliseconds=300),
        total_latency_ms=300,
    )
    t2 = Trace(
        agent=a1,
        external_trace_id="ext-2",
        status=TraceStatus.FAILED.value,
        error_message="Timeout",
        start_time=base_time + timedelta(hours=1),
    )
    t3 = Trace(
        agent=a2,
        external_trace_id="ext-3",
        status=TraceStatus.COMPLETED.value,
        start_time=base_time + timedelta(hours=2),
    )

    root = Span(
        trace=t1,
        name="root",
        span_type=SpanType.AGENT.value,
        status=SpanStatus.COMPLETED.value,
        metadata_={"level": 0},
        start_time=base_time,
    )
    child = Span(
        trace=t1,
        parent_span=root,
        name="llm-step",
        span_type=SpanType.LLM.value,
        status=SpanStatus.COMPLETED.value,
        metadata_={"level": 1},
        start_time=base_time + timedelta(milliseconds=50),
    )
    grandchild = Span(
        trace=t1,
        parent_span=child,
        name="tool-step",
        span_type=SpanType.TOOL.value,
        status=SpanStatus.COMPLETED.value,
        metadata_={"level": 2},
        start_time=base_time + timedelta(milliseconds=100),
    )
    llm_call = LLMCall(
        span=child,
        provider="openai",
        model_name="gpt-4o-mini",
        input_tokens=50,
        output_tokens=20,
        total_tokens=70,
        estimated_cost=Decimal("0.000100"),
        latency_ms=120,
        request_metadata={"temperature": 0.0},
        response_metadata={"finish_reason": "stop"},
    )
    tool_call = ToolCall(
        span=grandchild,
        tool_name="lookup_ticket",
        arguments={"ticket_id": "T-9"},
        result={"state": "open"},
        status=ToolCallStatus.COMPLETED.value,
        latency_ms=40,
    )
    eval_run = EvaluationRun(
        trace=t1,
        evaluator_version="v1.0",
        status=EvaluationRunStatus.COMPLETED.value,
        overall_score=Decimal("0.8800"),
    )

    db_session.add_all(
        [p1, p2, a1, a2, t1, t2, t3, root, child, grandchild, llm_call, tool_call, eval_run]
    )
    db_session.flush()

    # List omits JSONB payloads and filters correctly
    res = client.get(f"/api/v1/traces?project_id={p1.id}&sort_by=start_time&sort_order=asc")
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 2
    assert [i["id"] for i in body["items"]] == [str(t1.id), str(t2.id)]
    assert "input_data" not in body["items"][0]
    assert "output_data" not in body["items"][0]

    # Status + date range filters
    start_from = (base_time + timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
    filtered = client.get(
        f"/api/v1/traces?agent_id={a1.id}&status=failed&start_from={start_from}"
    )
    assert filtered.status_code == 200
    assert [i["id"] for i in filtered.json()["items"]] == [str(t2.id)]

    # Invalid date range and status
    assert (
        client.get(
            "/api/v1/traces?start_from=2026-12-02T00:00:00Z&start_to=2026-12-01T00:00:00Z"
        ).status_code
        == 422
    )
    assert client.get("/api/v1/traces?status=not_valid").status_code == 422

    # Trace detail
    detail = client.get(f"/api/v1/traces/{t1.id}")
    assert detail.status_code == 200
    d = detail.json()
    assert d["input_data"] == {"prompt": "Hello"}
    assert d["output_data"] == {"reply": "Hi"}
    assert d["span_count"] == 3
    assert d["evaluation_run_count"] == 1
    assert client.get(f"/api/v1/traces/{uuid.uuid4()}").status_code == 404

    # Nested spans hierarchy
    spans_res = client.get(f"/api/v1/traces/{t1.id}/spans")
    assert spans_res.status_code == 200
    spans_body = spans_res.json()
    assert spans_body["total"] == 3
    assert len(spans_body["items"]) == 1
    root_node = spans_body["items"][0]
    assert root_node["id"] == str(root.id)
    assert root_node["metadata"] == {"level": 0}
    assert root_node["children"][0]["id"] == str(child.id)
    assert root_node["children"][0]["children"][0]["id"] == str(grandchild.id)

    # LLM calls and tool calls
    llm_res = client.get(f"/api/v1/traces/{t1.id}/llm-calls")
    assert llm_res.status_code == 200
    assert llm_res.json()["total"] == 1
    assert llm_res.json()["items"][0]["total_tokens"] == 70
    assert llm_res.json()["items"][0]["estimated_cost"] == "0.000100"

    tool_res = client.get(f"/api/v1/traces/{t1.id}/tool-calls")
    assert tool_res.status_code == 200
    assert tool_res.json()["total"] == 1
    assert tool_res.json()["items"][0]["tool_name"] == "lookup_ticket"
    assert tool_res.json()["items"][0]["result"] == {"state": "open"}

    assert client.get(f"/api/v1/traces/{uuid.uuid4()}/spans").status_code == 404
    assert client.get(f"/api/v1/traces/{uuid.uuid4()}/llm-calls").status_code == 404
    assert client.get(f"/api/v1/traces/{uuid.uuid4()}/tool-calls").status_code == 404


def test_evaluation_retrieval_and_filtering(
    client: TestClient,
    db_session: Session,
) -> None:
    now = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
    project = Project(name="Eval Project")
    db_session.add(project)
    db_session.flush()
    grant_project_role(db_session, project, db_session.info["test_owner"])
    agent = Agent(project=project, name="Eval Agent")
    trace = Trace(agent=agent, status=TraceStatus.COMPLETED.value, start_time=now)

    run1 = EvaluationRun(
        trace=trace,
        evaluator_version="v1.0",
        status=EvaluationRunStatus.COMPLETED.value,
        overall_score=Decimal("0.9000"),
        started_at=now,
        completed_at=now + timedelta(seconds=5),
        created_at=now,
    )
    run2 = EvaluationRun(
        trace=trace,
        evaluator_version="v1.1",
        status=EvaluationRunStatus.COMPLETED.value,
        overall_score=Decimal("0.4500"),
        started_at=now + timedelta(hours=1),
        completed_at=now + timedelta(hours=1, seconds=5),
        created_at=now + timedelta(hours=1),
    )

    r1_a = EvaluationResult(
        evaluation_run=run1,
        metric_name="task_completion",
        score=Decimal("1.0000"),
        passed=True,
        explanation="All steps completed.",
        metadata_={"judge": "rule-based"},
    )
    r1_b = EvaluationResult(
        evaluation_run=run1,
        metric_name="security_assessment",
        score=Decimal("0.8000"),
        passed=True,
        explanation="No leakage.",
    )
    r2_a = EvaluationResult(
        evaluation_run=run2,
        metric_name="task_completion",
        score=Decimal("0.9000"),
        passed=True,
        explanation="Completed task.",
    )
    r2_b = EvaluationResult(
        evaluation_run=run2,
        metric_name="security_assessment",
        score=Decimal("0.2000"),
        passed=False,
        explanation="Sensitive pattern detected.",
    )

    db_session.add_all([project, agent, trace, run1, run2, r1_a, r1_b, r2_a, r2_b])
    db_session.flush()

    # List filtered by trace_id & combined metric_name + passed
    res = client.get(
        f"/api/v1/evaluations?trace_id={trace.id}&metric_name=security_assessment&passed=false"
    )
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == str(run2.id)
    assert body["items"][0]["result_count"] == 2

    # Combined metric_name + passed matches the SAME result row
    none_res = client.get(
        f"/api/v1/evaluations?trace_id={trace.id}&metric_name=task_completion&passed=false"
    )
    assert none_res.status_code == 200
    assert none_res.json()["total"] == 0

    # Date filter + inverted date range validation
    from_ts = (now + timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
    date_res = client.get(f"/api/v1/evaluations?created_from={from_ts}")
    assert date_res.status_code == 200
    assert [i["id"] for i in date_res.json()["items"]] == [str(run2.id)]
    assert (
        client.get(
            "/api/v1/evaluations?created_from=2026-12-06T00:00:00Z&created_to=2026-12-05T00:00:00Z"
        ).status_code
        == 422
    )

    # Evaluation run detail includes scores, explanations, metadata
    detail = client.get(f"/api/v1/evaluations/{run1.id}")
    assert detail.status_code == 200
    detail_body = detail.json()
    assert len(detail_body["results"]) == 2
    by_metric = {r["metric_name"]: r for r in detail_body["results"]}
    assert by_metric["task_completion"]["explanation"] == "All steps completed."
    assert by_metric["task_completion"]["metadata"] == {"judge": "rule-based"}
    assert by_metric["security_assessment"]["score"] == "0.8000"

    # Results endpoint filtering + 404 checks
    results_res = client.get(
        f"/api/v1/evaluations/{run2.id}/results?passed=false&metric_name=security_assessment"
    )
    assert results_res.status_code == 200
    assert results_res.json()["total"] == 1
    assert results_res.json()["items"][0]["explanation"] == "Sensitive pattern detected."

    assert client.get(f"/api/v1/evaluations/{uuid.uuid4()}").status_code == 404
    assert client.get(f"/api/v1/evaluations/{uuid.uuid4()}/results").status_code == 404


def test_openapi_schema_exposes_expected_phase_2b_routes(client: TestClient) -> None:
    res = client.get("/openapi.json")
    assert res.status_code == 200
    paths = res.json()["paths"]

    expected = {
        "/api/v1/health",
        "/api/v1/projects",
        "/api/v1/projects/{project_id}",
        "/api/v1/projects/{project_id}/agents",
        "/api/v1/agents/{agent_id}",
        "/api/v1/agents/{agent_id}/status",
        "/api/v1/traces",
        "/api/v1/traces/{trace_id}",
        "/api/v1/traces/{trace_id}/spans",
        "/api/v1/traces/{trace_id}/llm-calls",
        "/api/v1/traces/{trace_id}/tool-calls",
        "/api/v1/evaluations",
        "/api/v1/evaluations/{evaluation_run_id}",
        "/api/v1/evaluations/{evaluation_run_id}/results",
    }
    assert expected.issubset(set(paths.keys()))

    # Trace ingestion is POST /api/v1/traces; evaluation execution is POST /api/v1/evaluations
    assert set(paths["/api/v1/traces"].keys()) == {"get", "post"}
    assert set(paths["/api/v1/evaluations"].keys()) == {"get", "post"}
    for path in (
        "/api/v1/traces/{trace_id}",
        "/api/v1/traces/{trace_id}/spans",
        "/api/v1/traces/{trace_id}/llm-calls",
        "/api/v1/traces/{trace_id}/tool-calls",
        "/api/v1/evaluations/{evaluation_run_id}",
        "/api/v1/evaluations/{evaluation_run_id}/results",
    ):
        assert set(paths[path].keys()) == {"get"}
