"""PostgreSQL API integration tests for Phase 4.8 evaluation endpoints."""

from __future__ import annotations

import json
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session

from app.api.deps import Settings, get_current_user, get_db, get_settings
from app.api.v1.endpoints.evaluations import get_judge_provider
from app.db.session import get_engine
from app.evaluation import EvaluationEngine, build_default_registry
from app.evaluation.definitions import CriterionConfig, EvaluationDefinitionCreate
from app.evaluation.judge import JudgeRequest, JudgeResponse, JudgeUsage
from app.main import app
from app.models import (
    Agent,
    EvaluationRun,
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

SYNTH_API_KEY = "sk-SYNTHETIC_API_PHASE48_0123456789abcdef"


class _MockJudgeProvider:
    provider_name = "mock-provider"
    model_name = "mock-judge"

    def __init__(self) -> None:
        self.calls = 0

    def evaluate(self, request: JudgeRequest) -> JudgeResponse:
        _ = request
        self.calls += 1
        verdict = json.dumps(
            {
                "score": 0.9,
                "confidence": 0.8,
                "explanation": "Clear and accurate.",
                "evidence_references": ["trace.output_data"],
                "limitations": ["Mocked response."],
            }
        )
        return JudgeResponse(
            provider=self.provider_name,
            model=self.model_name,
            raw_text=verdict,
            latency_ms=15,
            usage=JudgeUsage(input_tokens=50, output_tokens=20, total_tokens=70),
        )


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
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


def _seed_workspace(
    session: Session,
) -> tuple[Project, Agent, Trace, Project, Agent]:
    now = datetime.now(UTC)
    project_a = Project(name="Eval API Project A")
    agent_a = Agent(project=project_a, name="Agent A", framework="langgraph")
    project_b = Project(name="Eval API Project B")
    agent_b = Agent(project=project_b, name="Agent B", framework="custom")
    session.add_all([project_a, project_b])
    session.flush()
    if "test_owner" in session.info:
        grant_project_role(session, project_a, session.info["test_owner"])
        grant_project_role(session, project_b, session.info["test_owner"])
    trace_a = Trace(
        agent=agent_a,
        status=TraceStatus.COMPLETED.value,
        input_data={"query": "Where is my order?"},
        output_data={"answer": f"Order shipped. {SYNTH_API_KEY}"},
        start_time=now,
        end_time=now + timedelta(milliseconds=100),
        total_latency_ms=100,
    )
    span_a = Span(
        trace=trace_a,
        name="tool_step",
        span_type=SpanType.TOOL.value,
        status=SpanStatus.COMPLETED.value,
        start_time=now,
        end_time=now + timedelta(milliseconds=100),
        latency_ms=100,
    )
    tool_a = ToolCall(
        span=span_a,
        tool_name="order_lookup",
        arguments={"order_id": "ORD-1"},
        result={"status": "shipped"},
        status=ToolCallStatus.COMPLETED.value,
        latency_ms=25,
    )
    session.add_all([project_a, agent_a, project_b, agent_b, trace_a, span_a, tool_a])
    session.flush()
    return project_a, agent_a, trace_a, project_b, agent_b


def _deterministic_criteria() -> list[dict[str, Any]]:
    return [
        {
            "type": "trace_execution_success",
            "metric_name": "exec_ok",
            "category": "task_completion",
            "params": {},
        },
        {
            "type": "tool_execution_success_rate",
            "metric_name": "tool_rate",
            "category": "tool_accuracy",
            "params": {"min_success_rate": 1.0},
        },
        {
            "type": "sensitive_data_exposure",
            "metric_name": "secret_scan",
            "category": "security",
            "params": {"severity": "critical"},
        },
    ]


def test_definition_lifecycle_uniqueness_ownership_and_immutability(
    client: TestClient,
    db_session: Session,
) -> None:
    project_a, agent_a, _trace_a, _project_b, agent_b = _seed_workspace(db_session)

    # Create valid project-scoped definition
    create_res = client.post(
        f"/api/v1/projects/{project_a.id}/evaluation-definitions",
        json={
            "agent_id": str(agent_a.id),
            "name": "Support Suite",
            "version": "1.0.0",
            "description": "Primary support checks",
            "criteria": _deterministic_criteria(),
        },
    )
    assert create_res.status_code == 201
    defn = create_res.json()
    assert defn["name"] == "Support Suite"
    assert defn["version"] == "1.0.0"
    assert defn["is_active"] is True
    assert len(defn["criteria"]) == 3

    # Duplicate (project_id, name, version) -> 409
    dup = client.post(
        f"/api/v1/projects/{project_a.id}/evaluation-definitions",
        json={
            "name": "Support Suite",
            "version": "1.0.0",
            "criteria": _deterministic_criteria(),
        },
    )
    assert dup.status_code == 409

    # Cross-project agent -> 422
    bad_agent = client.post(
        f"/api/v1/projects/{project_a.id}/evaluation-definitions",
        json={
            "agent_id": str(agent_b.id),
            "name": "Wrong Agent",
            "version": "1.0.0",
            "criteria": _deterministic_criteria(),
        },
    )
    assert bad_agent.status_code == 422

    # Unknown evaluator type / invalid params -> 422
    bad_eval = client.post(
        f"/api/v1/projects/{project_a.id}/evaluation-definitions",
        json={
            "name": "Unknown Eval",
            "version": "1.0.0",
            "criteria": [
                {
                    "type": "does_not_exist",
                    "metric_name": "x",
                    "category": "task_completion",
                    "params": {},
                }
            ],
        },
    )
    assert bad_eval.status_code == 422

    bad_params = client.post(
        f"/api/v1/projects/{project_a.id}/evaluation-definitions",
        json={
            "name": "Bad Params",
            "version": "1.0.0",
            "criteria": [
                {
                    "type": "tool_execution_success_rate",
                    "metric_name": "x",
                    "category": "tool_accuracy",
                    "params": {"min_success_rate": 2.5},
                }
            ],
        },
    )
    assert bad_params.status_code == 422

    # Missing project / missing agent -> 404
    assert (
        client.post(
            f"/api/v1/projects/{uuid.uuid4()}/evaluation-definitions",
            json={
                "name": "Missing Project",
                "version": "1.0.0",
                "criteria": _deterministic_criteria(),
            },
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/projects/{project_a.id}/evaluation-definitions",
            json={
                "agent_id": str(uuid.uuid4()),
                "name": "Missing Agent",
                "version": "1.0.0",
                "criteria": _deterministic_criteria(),
            },
        ).status_code
        == 404
    )

    # List & retrieve
    list_res = client.get(
        f"/api/v1/projects/{project_a.id}/evaluation-definitions?is_active=true&agent_id={agent_a.id}"
    )
    assert list_res.status_code == 200
    assert list_res.json()["total"] == 1
    assert list_res.json()["items"][0]["criterion_count"] == 3

    get_res = client.get(f"/api/v1/evaluation-definitions/{defn['id']}")
    assert get_res.status_code == 200
    assert get_res.json()["id"] == defn["id"]
    assert client.get(f"/api/v1/evaluation-definitions/{uuid.uuid4()}").status_code == 404

    # Immutability: no PUT or general PATCH for criteria/version; only /status exists
    assert (
        client.put(
            f"/api/v1/evaluation-definitions/{defn['id']}",
            json={"name": "hack"},
        ).status_code
        == 405
    )
    assert (
        client.patch(
            f"/api/v1/evaluation-definitions/{defn['id']}",
            json={"criteria": []},
        ).status_code
        == 405
    )
    assert (
        client.patch(
            f"/api/v1/evaluation-definitions/{defn['id']}/status",
            json={"is_active": False, "version": "2.0.0"},
        ).status_code
        == 422
    )

    # Deactivate and reactivate
    deact = client.patch(
        f"/api/v1/evaluation-definitions/{defn['id']}/status",
        json={"is_active": False},
    )
    assert deact.status_code == 200
    assert deact.json()["is_active"] is False

    react = client.patch(
        f"/api/v1/evaluation-definitions/{defn['id']}/status",
        json={"is_active": True},
    )
    assert react.status_code == 200
    assert react.json()["is_active"] is True


def test_trigger_evaluation_idempotency_inactive_and_filters(
    client: TestClient,
    db_session: Session,
) -> None:
    project_a, agent_a, trace_a, project_b, _agent_b = _seed_workspace(db_session)

    # Create definition in project A and another in project B
    def_a = client.post(
        f"/api/v1/projects/{project_a.id}/evaluation-definitions",
        json={
            "name": "Run Suite",
            "version": "1.0.0",
            "criteria": _deterministic_criteria(),
        },
    ).json()
    def_b = client.post(
        f"/api/v1/projects/{project_b.id}/evaluation-definitions",
        json={
            "name": "Other Suite",
            "version": "1.0.0",
            "criteria": _deterministic_criteria(),
        },
    ).json()

    # Run evaluation -> 201, sensitive data detected without leaking raw key
    run_res = client.post(
        "/api/v1/evaluations",
        json={
            "trace_id": str(trace_a.id),
            "definition_id": def_a["id"],
            "idempotency_key": "api-run-1",
        },
    )
    assert run_res.status_code == 201
    assert SYNTH_API_KEY not in run_res.text
    run_body = run_res.json()
    assert run_body["status"] == "completed"
    assert len(run_body["results"]) == 3
    assert run_body["definition_id"] == def_a["id"]
    assert run_body["idempotency_key"] == "api-run-1"

    # Exact idempotent replay while active -> 200 OK returning same persisted run
    dup_run = client.post(
        "/api/v1/evaluations",
        json={
            "trace_id": str(trace_a.id),
            "definition_id": def_a["id"],
            "idempotency_key": "api-run-1",
        },
    )
    assert dup_run.status_code == 200
    assert dup_run.json()["id"] == run_body["id"]

    # Same idempotency_key reused for a DIFFERENT definition in project A -> 409 Conflict
    def_a2 = client.post(
        f"/api/v1/projects/{project_a.id}/evaluation-definitions",
        json={
            "name": "Run Suite Alt",
            "version": "1.0.0",
            "criteria": _deterministic_criteria(),
        },
    ).json()
    diff_def_run = client.post(
        "/api/v1/evaluations",
        json={
            "trace_id": str(trace_a.id),
            "definition_id": def_a2["id"],
            "idempotency_key": "api-run-1",
        },
    )
    assert diff_def_run.status_code == 409

    # Cross-project definition mismatch -> 422
    mismatch = client.post(
        "/api/v1/evaluations",
        json={"trace_id": str(trace_a.id), "definition_id": def_b["id"]},
    )
    assert mismatch.status_code == 422

    # Missing trace / missing definition -> 404
    assert (
        client.post(
            "/api/v1/evaluations",
            json={"trace_id": str(uuid.uuid4()), "definition_id": def_a["id"]},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/evaluations",
            json={"trace_id": str(trace_a.id), "definition_id": str(uuid.uuid4())},
        ).status_code
        == 404
    )

    # Deactivate definition: exact replay still returns previously persisted run (200 OK)...
    client.patch(
        f"/api/v1/evaluation-definitions/{def_a['id']}/status",
        json={"is_active": False},
    )
    replay_after_deactivate = client.post(
        "/api/v1/evaluations",
        json={
            "trace_id": str(trace_a.id),
            "definition_id": def_a["id"],
            "idempotency_key": "api-run-1",
        },
    )
    assert replay_after_deactivate.status_code == 200
    assert replay_after_deactivate.json()["id"] == run_body["id"]

    # ...while NEW evaluations on the inactive definition are still rejected (422)
    inactive_run = client.post(
        "/api/v1/evaluations",
        json={"trace_id": str(trace_a.id), "definition_id": def_a["id"]},
    )
    assert inactive_run.status_code == 422
    inactive_new_key = client.post(
        "/api/v1/evaluations",
        json={
            "trace_id": str(trace_a.id),
            "definition_id": def_a["id"],
            "idempotency_key": "api-run-2",
        },
    )
    assert inactive_new_key.status_code == 422

    # Extended GET filters on /evaluations and /evaluations/{id}/results
    by_proj = client.get(
        f"/api/v1/evaluations?project_id={project_a.id}&agent_id={agent_a.id}"
        f"&definition_id={def_a['id']}"
    )
    assert by_proj.status_code == 200
    assert by_proj.json()["total"] == 1

    res_sec = client.get(
        f"/api/v1/evaluations/{run_body['id']}/results?status=failed&category=security"
    )
    assert res_sec.status_code == 200
    assert res_sec.json()["total"] == 1
    assert res_sec.json()["items"][0]["metric_name"] == "secret_scan"
    assert SYNTH_API_KEY not in res_sec.text


def test_llm_judge_safety_gates_through_api(
    client: TestClient,
    db_session: Session,
) -> None:
    project_a, _agent_a, trace_a, _project_b, _agent_b = _seed_workspace(db_session)

    # Default registry must remain strictly deterministic (no llm_judge).
    assert "llm_judge" not in build_default_registry()

    judge_def = client.post(
        f"/api/v1/projects/{project_a.id}/evaluation-definitions",
        json={
            "name": "Judge Suite",
            "version": "1.0.0",
            "criteria": [
                {
                    "type": "llm_judge",
                    "metric_name": "judge_quality",
                    "category": "response_correctness",
                    "params": {
                        "rubric": "Check clarity and helpfulness.",
                        "allow_external_llm": True,
                        "include_outputs": True,
                    },
                }
            ],
        },
    ).json()

    # 1) Server kill-switch disabled -> SKIPPED (no external call)
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        llm_judge_enabled=False,
    )
    res_off = client.post(
        "/api/v1/evaluations",
        json={"trace_id": str(trace_a.id), "definition_id": judge_def["id"]},
    )
    assert res_off.status_code == 201
    r0 = res_off.json()["results"][0]
    assert r0["status"] == "skipped"
    assert r0["metadata"]["reason"] == "llm_judge_disabled_by_server"

    # 2) Server enabled, missing credentials -> SKIPPED (no external call)
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        llm_judge_enabled=True,
        llm_provider="openai_compatible",
        llm_base_url="https://judge.example.com/v1",
        llm_api_key=SecretStr(""),
        llm_model="",
    )
    res_nocred = client.post(
        "/api/v1/evaluations",
        json={"trace_id": str(trace_a.id), "definition_id": judge_def["id"]},
    )
    assert res_nocred.status_code == 201
    r1 = res_nocred.json()["results"][0]
    assert r1["status"] == "skipped"
    assert r1["metadata"]["reason"] == "judge_credentials_missing"

    # 3) Server enabled, invalid provider config -> 422 without leaking secrets
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        llm_judge_enabled=True,
        llm_provider="unsupported_vendor",
        llm_base_url="https://judge.example.com/v1",
        llm_api_key=SecretStr(SYNTH_API_KEY),
        llm_model="m",
    )
    res_bad = client.post(
        "/api/v1/evaluations",
        json={"trace_id": str(trace_a.id), "definition_id": judge_def["id"]},
    )
    assert res_bad.status_code == 422
    assert SYNTH_API_KEY not in res_bad.text

    # 4) Server enabled + injected MockJudgeProvider -> PASSED cleanly
    mock = _MockJudgeProvider()
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        llm_judge_enabled=True,
        llm_provider="openai_compatible",
        llm_base_url="https://judge.example.com/v1",
        llm_api_key=SecretStr(SYNTH_API_KEY),
        llm_model="mock-judge",
    )
    app.dependency_overrides[get_judge_provider] = lambda: mock
    res_ok = client.post(
        "/api/v1/evaluations",
        json={"trace_id": str(trace_a.id), "definition_id": judge_def["id"]},
    )
    assert res_ok.status_code == 201
    assert mock.calls == 1
    assert SYNTH_API_KEY not in res_ok.text
    r_ok = res_ok.json()["results"][0]
    assert r_ok["status"] == "passed"
    assert r_ok["score"] == "0.9000"
    assert r_ok["metadata"]["verdict_is_probabilistic"] is True


def test_llm_consent_disabled_ignores_invalid_provider_config(
    client: TestClient,
    db_session: Session,
) -> None:
    project_a, _agent_a, trace_a, _project_b, _agent_b = _seed_workspace(db_session)

    # Unsafe/invalid provider configuration (SSRF metadata IP & HTTP)
    unsafe_settings = Settings(
        _env_file=None,
        llm_judge_enabled=True,
        llm_provider="openai_compatible",
        llm_base_url="http://169.254.169.254/latest/meta-data",
        llm_api_key=SecretStr(SYNTH_API_KEY),
        llm_model="m",
    )
    app.dependency_overrides[get_settings] = lambda: unsafe_settings

    # Definition with allow_external_llm=False alongside a deterministic criterion
    no_consent_def = client.post(
        f"/api/v1/projects/{project_a.id}/evaluation-definitions",
        json={
            "name": "Mixed No Consent",
            "version": "1.0.0",
            "criteria": [
                {
                    "type": "trace_execution_success",
                    "metric_name": "exec_ok",
                    "category": "task_completion",
                    "params": {},
                },
                {
                    "type": "llm_judge",
                    "metric_name": "judge_opt_out",
                    "category": "response_correctness",
                    "params": {
                        "rubric": "Check clarity.",
                        "allow_external_llm": False,
                        "include_outputs": True,
                    },
                },
            ],
        },
    ).json()

    ok_res = client.post(
        "/api/v1/evaluations",
        json={"trace_id": str(trace_a.id), "definition_id": no_consent_def["id"]},
    )
    assert ok_res.status_code == 201
    by_metric = {r["metric_name"]: r for r in ok_res.json()["results"]}
    assert by_metric["exec_ok"]["status"] == "passed"
    assert by_metric["judge_opt_out"]["status"] == "skipped"
    assert by_metric["judge_opt_out"]["metadata"]["reason"] == "external_llm_consent_disabled"
    assert SYNTH_API_KEY not in ok_res.text

    # Same unsafe provider config WITH allow_external_llm=True -> rejected (422)
    consent_def = client.post(
        f"/api/v1/projects/{project_a.id}/evaluation-definitions",
        json={
            "name": "Mixed With Consent",
            "version": "1.0.0",
            "criteria": [
                {
                    "type": "llm_judge",
                    "metric_name": "judge_opt_in",
                    "category": "response_correctness",
                    "params": {
                        "rubric": "Check clarity.",
                        "allow_external_llm": True,
                        "include_outputs": True,
                    },
                }
            ],
        },
    ).json()
    rejected = client.post(
        "/api/v1/evaluations",
        json={"trace_id": str(trace_a.id), "definition_id": consent_def["id"]},
    )
    assert rejected.status_code == 422
    assert SYNTH_API_KEY not in rejected.text


def test_engine_commit_false_respects_caller_transaction(db_session: Session) -> None:
    project_a, _agent_a, trace_a, _project_b, _agent_b = _seed_workspace(db_session)
    engine = EvaluationEngine(build_default_registry())
    outcome = engine.evaluate_trace(
        db_session,
        trace_a.id,
        definition=EvaluationDefinitionCreate(
            project_id=project_a.id,
            name="Flush Only",
            version="1.0.0",
            criteria=[
                CriterionConfig.model_validate(_deterministic_criteria()[0]),
            ],
        ),
        commit=False,
    )
    assert db_session.get(EvaluationRun, outcome.run_id) is not None
    db_session.rollback()
    assert db_session.get(EvaluationRun, outcome.run_id) is None
