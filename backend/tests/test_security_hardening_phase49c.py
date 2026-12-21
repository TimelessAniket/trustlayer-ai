"""Regression tests for Phase 4.9C security and privacy hardening fixes."""

from __future__ import annotations

import socket
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.core.config import Settings
from app.db.session import get_engine
from app.evaluation.judge import JudgeResponseError, JudgeUnavailableError
from app.evaluation.judge.providers.openai_compatible import verify_resolved_host_ips
from app.main import ALLOWED_CORS_HEADERS, ALLOWED_CORS_METHODS, RequestSizeLimitMiddleware, app
from app.models import (
    Agent,
    EvaluationDefinition,
    EvaluationResult,
    EvaluationRun,
    Project,
    Span,
    SpanStatus,
    SpanType,
    Trace,
    TraceStatus,
)
from tests.auth_helpers import create_test_user, grant_project_role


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


def test_security_headers_attached_to_api_responses(client: TestClient) -> None:
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["referrer-policy"] == "no-referrer"
    assert res.headers["cache-control"] == "no-store"


def test_request_size_limit_rejects_oversized_content_length_and_stream() -> None:
    mini = FastAPI()

    @mini.post("/echo")
    async def echo(request: Request) -> dict[str, int]:
        body = await request.body()
        return {"bytes": len(body)}

    mini.add_middleware(RequestSizeLimitMiddleware, max_bytes=1024)

    with TestClient(mini) as tc:
        ok = tc.post("/echo", content=b"a" * 512)
        assert ok.status_code == 200
        assert ok.json() == {"bytes": 512}

        too_big = tc.post("/echo", content=b"a" * 2048)
        assert too_big.status_code == 413
        assert too_big.json()["code"] == "payload_too_large"
        assert too_big.headers["x-content-type-options"] == "nosniff"

        # Streamed body without Content-Length header
        def chunks():
            yield b"x" * 600
            yield b"y" * 600

        too_big_stream = tc.post("/echo", content=chunks())
        assert too_big_stream.status_code == 413
        assert too_big_stream.json()["code"] == "payload_too_large"


def test_cors_hardening_disables_credentials_with_wildcard() -> None:
    from fastapi.middleware.cors import CORSMiddleware

    from app.main import create_app

    wildcard_settings = Settings(_env_file=None, cors_origins=["*"])
    with patch("app.main.get_settings", return_value=wildcard_settings):
        hardened = create_app()

    cors_entries = [m for m in hardened.user_middleware if m.cls is CORSMiddleware]
    assert len(cors_entries) == 1
    opts = cors_entries[0].kwargs
    assert opts["allow_credentials"] is False
    assert opts["allow_methods"] == ALLOWED_CORS_METHODS
    assert opts["allow_headers"] == ALLOWED_CORS_HEADERS


@pytest.mark.parametrize(
    ("resolved_ip", "allow_localhost"),
    [
        ("169.254.169.254", False),
        ("10.0.0.5", False),
        ("192.168.1.10", False),
        ("127.0.0.1", False),
    ],
)
def test_dns_ssrf_guard_blocks_internal_resolved_ips(
    resolved_ip: str,
    allow_localhost: bool,
) -> None:
    fake_addrinfo = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (resolved_ip, 443))]
    with patch("app.evaluation.judge.providers.openai_compatible.socket.getaddrinfo") as mock_dns:
        mock_dns.return_value = fake_addrinfo
        with pytest.raises(JudgeResponseError, match="disallowed IP"):
            verify_resolved_host_ips(
                "https://evil.example.com/v1",
                allow_localhost_http=allow_localhost,
            )


def test_dns_ssrf_guard_allows_public_and_dev_loopback_and_handles_failure() -> None:
    public_info = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    with patch("app.evaluation.judge.providers.openai_compatible.socket.getaddrinfo") as mock_dns:
        mock_dns.return_value = public_info
        verify_resolved_host_ips("https://api.example.com/v1", allow_localhost_http=False)

    loopback_info = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 11434))]
    with patch("app.evaluation.judge.providers.openai_compatible.socket.getaddrinfo") as mock_dns:
        mock_dns.return_value = loopback_info
        verify_resolved_host_ips("http://localhost:11434/v1", allow_localhost_http=True)

    with patch(
        "app.evaluation.judge.providers.openai_compatible.socket.getaddrinfo",
        side_effect=socket.gaierror("dns failed"),
    ):
        with pytest.raises(JudgeUnavailableError):
            verify_resolved_host_ips("https://api.example.com/v1")


def test_agent_search_escapes_sql_wildcards(
    client: TestClient,
    db_session: Session,
) -> None:
    project = Project(name="Search Escape Project")
    db_session.add(project)
    db_session.flush()
    grant_project_role(db_session, project, db_session.info["test_owner"])
    a1 = Agent(project=project, name="agent_100%_real", framework="custom")
    a2 = Agent(project=project, name="agentX1000Xreal", framework="custom")
    db_session.add_all([project, a1, a2])
    db_session.flush()

    res_pct = client.get(f"/api/v1/projects/{project.id}/agents?search=100%25")
    assert res_pct.status_code == 200
    assert [item["name"] for item in res_pct.json()["items"]] == ["agent_100%_real"]

    res_under = client.get(f"/api/v1/projects/{project.id}/agents?search=agent_")
    assert res_under.status_code == 200
    assert [item["name"] for item in res_under.json()["items"]] == ["agent_100%_real"]


def test_project_delete_cascades_all_evaluation_records(
    client: TestClient,
    db_session: Session,
) -> None:
    now = datetime.now(UTC)
    project = Project(name="Cascade Eval Project")
    db_session.add(project)
    db_session.flush()
    grant_project_role(db_session, project, db_session.info["test_owner"])
    agent = Agent(project=project, name="Cascade Agent", framework="langgraph")
    trace = Trace(
        agent=agent,
        status=TraceStatus.COMPLETED.value,
        start_time=now,
        end_time=now + timedelta(milliseconds=10),
        total_latency_ms=10,
    )
    span = Span(
        trace=trace,
        name="root",
        span_type=SpanType.AGENT.value,
        status=SpanStatus.COMPLETED.value,
        start_time=now,
        end_time=now + timedelta(milliseconds=10),
        latency_ms=10,
    )
    defn = EvaluationDefinition(
        project=project,
        agent=agent,
        name="Cascade Def",
        version="1.0.0",
        criteria=[],
    )
    run = EvaluationRun(
        trace=trace,
        definition=defn,
        evaluator_version="0.1.0",
        status="completed",
    )
    result = EvaluationResult(
        evaluation_run=run,
        metric_name="exec_ok",
        status="passed",
        score=1,
        passed=True,
    )
    db_session.add_all([project, agent, trace, span, defn, run, result])
    db_session.flush()
    pid = project.id
    rid = run.id
    did = defn.id

    del_res = client.delete(f"/api/v1/projects/{pid}")
    assert del_res.status_code == 204

    assert db_session.scalar(select(func.count(Project.id)).where(Project.id == pid)) == 0
    assert (
        db_session.scalar(
            select(func.count(EvaluationDefinition.id)).where(EvaluationDefinition.id == did)
        )
        == 0
    )
    assert (
        db_session.scalar(select(func.count(EvaluationRun.id)).where(EvaluationRun.id == rid)) == 0
    )
    assert (
        db_session.scalar(
            select(func.count(EvaluationResult.id)).where(
                EvaluationResult.evaluation_run_id == rid
            )
        )
        == 0
    )
