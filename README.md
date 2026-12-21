# TrustLayer AI

**Agent Evaluation, Observability & Governance Platform**

TrustLayer AI helps engineering teams observe, evaluate, and govern AI agent systems across any framework. It captures structured execution traces (spans, LLM calls, and tool calls), persists versioned evaluation definitions, runs deterministic and optional consent-gated LLM-as-judge checks, and tracks reproducible evaluation scores over time.

> **Project Status:** Phase 4.9 complete — FastAPI backend, PostgreSQL 16 schema/migrations, REST APIs, atomic trace ingestion, standalone Python SDK (`sdk/`), optional LangGraph integration (`integrations/langgraph/`), 13 built-in deterministic evaluators, optional consent-gated LLM judge core & OpenAI-compatible adapter, and API security hardening are implemented and tested.
>
> **Not yet implemented:** Authentication/RBAC, Celery background workers, batch evaluation, frontend observability dashboard UI, and PyPI package publishing. Do **not** expose directly to untrusted networks or production multi-tenant traffic.

## Architecture Overview

```text
┌────────────────────────┐     ┌─────────────────────────┐
│  Custom Python Agent   │     │   LangGraph Agent       │
│  (any framework)       │     │   (optional package)    │
└───────────┬────────────┘     └────────────┬────────────┘
            │                               │
            │                  ┌────────────▼────────────┐
            │                  │  trustlayer-langgraph   │
            │                  │  (callbacks + wrapper)  │
            │                  └────────────┬────────────┘
            └───────────────┬───────────────┘
                            │
               ┌────────────▼────────────┐
               │   trustlayer SDK        │
               │   (sync/async httpx)    │
               └────────────┬────────────┘
                            │ POST /api/v1/traces
               ┌────────────▼────────────┐      ┌─────────────────┐
               │   FastAPI Backend       ├─────►│  PostgreSQL 16  │
               │   • REST API (/api/v1)  │      │  (9 tables)     │
               │   • Evidence Loader     │      └─────────────────┘
               │   • Evaluation Engine   │      ┌─────────────────┐
               │   • 13 Deterministic    ├─────►│  Redis 7        │
               │     Evaluators          │      │  (configured)   │
               │   • Optional LLM Judge  │      └─────────────────┘
               └────────────┬────────────┘
                            │ (optional, consent-gated)
               ┌────────────▼────────────┐
               │ OpenAI-Compatible API   │
               │ (disabled by default)   │
               └─────────────────────────┘
```

## Key Capabilities

- **Framework-independent trace ingestion:** Atomic single-transaction persistence of traces, nested spans, LLM calls, and tool calls (`POST /api/v1/traces`).
- **Standalone Python SDK (`sdk/`):** Sync (`TrustLayer`) and async (`AsyncTrustLayer`) clients with automatic or manual submission, nested `ContextVar` spans, and zero backend/LangGraph dependencies.
- **Optional LangGraph integration (`integrations/langgraph/`):** Automatic capture for `invoke()`, `ainvoke()`, `stream()`, `astream()`, and `astream_events(version="v2")` with privacy-first `RedactionConfig` defaults.
- **Versioned evaluation definitions:** Immutable `(project_id, name, version)` rulesets with DB-enforced project/agent ownership and category matching.
- **Deterministic evaluation engine:** 13 built-in evaluators across `task_completion`, `response_correctness`, `tool_accuracy`, and `security`, with `Decimal` aggregation, honest `skipped` handling, and reproducible `definition_snapshot`s.
- **Optional LLM-as-judge:** Provider-independent `JudgeProvider` contract, pre-egress redaction, untrusted-data framing, strict JSON verdict parsing, and SSRF-defensive `OpenAICompatibleJudgeProvider` (disabled by default).

## Technology Stack

- **Backend (`backend/`):** Python 3.11+, FastAPI, SQLAlchemy 2.x, PostgreSQL 16, Alembic, Pydantic, `httpx`, Redis 7 (configured), Celery (skeleton only)
- **SDK (`sdk/`):** Python 3.11+, `httpx` only
- **LangGraph Integration (`integrations/langgraph/`):** Python 3.11+, `trustlayer`, `langgraph==0.6.11`, `langchain-core==1.9.5` (tested baseline)
- **Frontend (`frontend/`):** React, TypeScript, Vite, Tailwind CSS (Phase 1 starter scaffold)

## Repository Structure

```text
trustlayer-ai/
├── .env.example                 # Local environment variable placeholders
├── docker-compose.yml           # Local PostgreSQL 16 (port 5433) & Redis 7 (port 6379)
├── docs/
│   ├── api.md                   # Complete REST API reference (/api/v1)
│   ├── evaluations.md           # Evaluation engine, evaluators, scoring & judge guide
│   └── security-and-privacy.md  # Security controls, privacy defaults & deployment notes
├── backend/                     # FastAPI API, models, Alembic, evaluation engine
├── sdk/                         # Standalone Python SDK (trustlayer)
├── integrations/langgraph/      # Optional LangGraph integration (trustlayer-langgraph)
└── frontend/                    # React + TypeScript + Vite + Tailwind CSS starter
```

## Documentation

- **[Backend REST API Reference](docs/api.md)** — all `/api/v1` endpoints, request/response schemas, filtering, pagination, errors, and idempotency semantics.
- **[Evaluation Engine Guide](docs/evaluations.md)** — definition versioning, all 13 deterministic evaluators, result statuses, scoring, snapshots, and optional LLM judge configuration.
- **[Security & Privacy Guide](docs/security-and-privacy.md)** — request limits, CORS, security headers, redaction limits, SSRF defenses, DNS rebinding residual risk, and pre-deployment requirements.
- **[Python SDK README](sdk/README.md)** — local install, sync/async clients, nested spans, LLM/tool recording, manual submission, and error policies.
- **[LangGraph Integration README](integrations/langgraph/README.md)** — local install, `invoke`/`ainvoke`/`stream`/`astream`/`astream_events`, callback preservation, and privacy defaults.

## Local Development Setup (Windows PowerShell)

### 1. Configure Environment

```powershell
Copy-Item .env.example .env
```

Local defaults in `.env.example` target Docker services bound strictly to `127.0.0.1` (PostgreSQL on port `5433` to avoid colliding with a native Windows PostgreSQL service on `5432`, Redis on port `6379`). External LLM judging is disabled by default (`LLM_JUDGE_ENABLED=false`). Replace default credentials before any non-local deployment; see [docs/security-and-privacy.md](docs/security-and-privacy.md).

### 2. Start PostgreSQL & Redis

```powershell
docker compose up -d
docker compose ps
```

### 3. Install Backend, Run Migrations & Start API

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

On macOS/Linux, activate the virtual environment with `source .venv/bin/activate`.

API & docs:
- `GET http://127.0.0.1:8000/api/v1/health` *(process liveness only)*
- `http://127.0.0.1:8000/docs` *(interactive OpenAPI UI)*

### 4. Install Local SDK & Optional LangGraph Integration

Neither package is published to PyPI yet. Install locally from the repository root:

```powershell
pip install -e ./sdk
pip install -e ./integrations/langgraph   # optional
```

### 5. Start Frontend Starter

```powershell
cd frontend
npm.cmd install   # use npm instead of npm.cmd outside restricted PowerShell policies
npm.cmd run dev
```

Default URL: `http://127.0.0.1:5173`.

## Running Tests & Lint

```powershell
# Backend (requires local Docker PostgreSQL on port 5433)
backend\.venv\Scripts\pytest.exe -c backend/pyproject.toml backend/tests -v
backend\.venv\Scripts\ruff.exe check --config backend/pyproject.toml backend

# Standalone Python SDK (no DB/Docker required)
backend\.venv\Scripts\pytest.exe -c sdk/pyproject.toml sdk/tests -q

# Optional LangGraph integration (no DB/Docker required)
$env:PYTHONPATH='integrations/langgraph/src;sdk/src'
backend\.venv\Scripts\pytest.exe -c integrations/langgraph/pyproject.toml integrations/langgraph/tests -q
```

## Current Implementation Status

**Implemented & Verified (Phases 1–4.9):**
- Monorepo separating `backend/`, `sdk/`, `integrations/langgraph/`, `frontend/`, and `docs/`.
- PostgreSQL 16 schema (9 tables) with linear Alembic chain (`97d450612170` → `2820de76130e` → `4f92a7c1d8b3`).
- REST APIs for projects, agents, trace ingestion/retrieval, immutable evaluation definitions, and synchronous evaluation runs/results.
- Standalone Python SDK (`trustlayer`) and optional LangGraph instrumentation (`trustlayer-langgraph`).
- Evaluation engine with 13 deterministic evaluators and optional consent-gated `llm_judge` (`OpenAICompatibleJudgeProvider` verified with mocked HTTP).
- Security hardening: request size limit (`10 MiB`), explicit CORS hardening, security headers, SQL wildcard escaping, and SSRF/DNS validation for judge URLs.

- **Known Limitations (Not Yet Implemented):**
  - No browser `HttpOnly` cookie session flow/CSRF, email invitations, or password-reset email delivery yet.
  - No automated data retention/TTL purge, `/ready` DB/Redis probe, or production deployment manifests.
  - No Celery tasks/workers or batch evaluation endpoints (`celery_app.py` is a configuration skeleton).
  - No frontend observability dashboard UI (`frontend/` is a Phase 1 starter).
  - No live third-party LLM provider calls verified yet (mocked `httpx.MockTransport` tests only); no DNS-rebinding IP pinning or judge pricing settings wiring yet.
  - No trace-level `tool_calls_captured` flag (empty `tool_calls` collections return `skipped`).
  - `trustlayer` and `trustlayer-langgraph` are local monorepo packages (not published to PyPI).
