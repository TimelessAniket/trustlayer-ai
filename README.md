# TrustLayer AI

**Agent Evaluation, Observability & Governance Platform**

TrustLayer AI is a production-oriented platform designed to help teams evaluate, observe, and govern AI agent systems.

> **Project Status:** Phase 3A — Project Foundation, Database Architecture, REST API, and Trace Ingestion API are implemented. Authentication, LangGraph integration, Python SDK, evaluation engine, Celery jobs, and dashboard UI are not yet implemented.

## Technology Stack

### Backend (`backend/`)
- **Python 3.11+**
- **FastAPI** — API framework
- **SQLAlchemy 2.0** — ORM and database access
- **PostgreSQL** — Primary relational database
- **Alembic** — Database schema migrations
- **Redis** — Broker and cache infrastructure
- **Celery** — Asynchronous background task queue
- **LangGraph** — Agent workflow orchestration framework

### Frontend (`frontend/`)
- **React**
- **TypeScript**
- **Vite**
- **Tailwind CSS**

## Repository Structure

```text
trustlayer-ai/
├── .env.example          # Shared environment variable placeholders
├── .gitignore
├── docker-compose.yml    # Local PostgreSQL and Redis services
├── README.md
├── backend/              # FastAPI service, DB/migration setup, Celery config
└── frontend/             # React + TypeScript + Vite + Tailwind CSS app
```

## Local Setup

### 1. Environment Configuration

Copy the example environment file and update values as needed:

```powershell
Copy-Item .env.example .env
```

Key variables:
- `DATABASE_URL` — PostgreSQL SQLAlchemy connection URL (`postgresql+psycopg://...`)
- `REDIS_URL` — Redis connection URL
- `LLM_API_KEY` — Placeholder for your LLM provider API key
- `LLM_MODEL` — Placeholder for the target LLM model identifier

Optionally, copy `frontend/.env.example` to `frontend/.env` if you need to override `VITE_API_BASE_URL`.

### 2. Infrastructure Services (PostgreSQL & Redis)

Requires Docker Desktop / Docker Engine with Compose:

```powershell
docker compose up -d
```

To stop services:

```powershell
docker compose down
```

> Local development defaults in `docker-compose.yml` are strictly for local use. Change credentials before deploying to any shared or non-local environment.

### 3. Backend Setup & Run

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

On macOS/Linux, activate the virtual environment with `source .venv/bin/activate`.

Health-check endpoint:
- `GET http://localhost:8000/api/v1/health`

Note: In Phase 1, `/api/v1/health` reports service liveness metadata only. It does not probe PostgreSQL or Redis connectivity yet.

### 4. Frontend Setup & Run

```powershell
cd frontend
npm install
npm run dev
```

On Windows PowerShell where script execution policy blocks `npm.ps1`, use `npm.cmd` instead.

Default dev server URL:
- `http://localhost:5173`

## Trace Ingestion API (`POST /api/v1/traces`)

External agents (regardless of framework) submit a complete execution trace to TrustLayer AI in one atomic HTTP request:

- **Endpoint:** `POST http://localhost:8000/api/v1/traces`
- **Success status:** `201 Created`
- **Atomicity:** The trace, spans, LLM calls, and tool calls are persisted in a single PostgreSQL transaction. Any validation or persistence error rolls back the entire submission.
- **Span references:** Each span uses a client-scoped `span_id` (any unique non-empty string up to 255 chars). Child spans set `parent_span_id` to another submitted span's `span_id`; `llm_calls` and `tool_calls` reference submitted spans via `span_id`. The server generates PostgreSQL UUIDs and returns the mapping in `span_id_map`.
- **Limits:** Up to `500` spans, `500` LLM calls, `500` tool calls, and max span nesting depth of `64` per submission.
- **Duplicate protection:** `(agent_id, external_trace_id)` is unique when `external_trace_id` is non-null. Resubmitting the same pair returns `409 Conflict` without overwriting the existing trace.
- **Timestamps:** All timestamps must be timezone-aware ISO 8601 strings (e.g., `2026-12-20T10:00:00Z`). If `end_time` is provided and `total_latency_ms` / `latency_ms` is omitted, duration is computed automatically. If `total_tokens` is omitted on an LLM call, it defaults to `input_tokens + output_tokens`.
- **Note on trace metadata:** The current database schema stores structured step metadata on individual `spans.metadata` records rather than a trace-level `metadata` column. Do not include API keys or secrets in metadata fields.

### Example Request

```json
{
  "project_id": "11111111-1111-1111-1111-111111111111",
  "agent_id": "22222222-2222-2222-2222-222222222222",
  "external_trace_id": "run-2026-12-20-001",
  "status": "completed",
  "input_data": { "query": "Summarize Q4 metrics" },
  "output_data": { "answer": "Revenue increased by 12%." },
  "start_time": "2026-12-20T10:00:00Z",
  "end_time": "2026-12-20T10:00:01.250Z",
  "spans": [
    {
      "span_id": "root",
      "parent_span_id": null,
      "name": "agent_execution",
      "span_type": "agent",
      "status": "completed",
      "metadata": { "framework": "custom", "version": "1.0" },
      "start_time": "2026-12-20T10:00:00Z",
      "end_time": "2026-12-20T10:00:01.250Z"
    },
    {
      "span_id": "llm-1",
      "parent_span_id": "root",
      "name": "plan_step",
      "span_type": "llm",
      "status": "completed",
      "input_data": { "messages": [{ "role": "user", "content": "Summarize Q4 metrics" }] },
      "output_data": { "content": "Calling report tool" },
      "start_time": "2026-12-20T10:00:00.100Z",
      "end_time": "2026-12-20T10:00:00.700Z"
    },
    {
      "span_id": "tool-1",
      "parent_span_id": "llm-1",
      "name": "fetch_metrics",
      "span_type": "tool",
      "status": "completed",
      "start_time": "2026-12-20T10:00:00.750Z",
      "end_time": "2026-12-20T10:00:01.100Z"
    }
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
      "request_metadata": { "temperature": 0.1 },
      "response_metadata": { "finish_reason": "tool_calls" }
    }
  ],
  "tool_calls": [
    {
      "span_id": "tool-1",
      "tool_name": "fetch_q4_metrics",
      "arguments": { "quarter": "Q4" },
      "result": { "growth_pct": 12.0 },
      "status": "completed",
      "latency_ms": 340
    }
  ]
}
```

### Example Response (`201 Created`)

```json
{
  "id": "33333333-3333-3333-3333-333333333333",
  "project_id": "11111111-1111-1111-1111-111111111111",
  "agent_id": "22222222-2222-2222-2222-222222222222",
  "external_trace_id": "run-2026-12-20-001",
  "status": "completed",
  "span_count": 3,
  "llm_call_count": 1,
  "tool_call_count": 1,
  "span_id_map": {
    "root": "44444444-4444-4444-4444-444444444444",
    "llm-1": "55555555-5555-5555-5555-555555555555",
    "tool-1": "66666666-6666-6666-6666-666666666666"
  },
  "created_at": "2026-12-20T10:00:02.000000Z"
}
```

After ingestion, retrieve the trace via:
- `GET /api/v1/traces/{id}`
- `GET /api/v1/traces/{id}/spans`
- `GET /api/v1/traces/{id}/llm-calls`
- `GET /api/v1/traces/{id}/tool-calls`

### Common Error Responses

| Status | Cause |
|---|---|
| `404 Not Found` | `project_id` or `agent_id` does not exist |
| `409 Conflict` | Duplicate `(agent_id, external_trace_id)` or DB integrity conflict |
| `422 Unprocessable Entity` | Project-agent mismatch, duplicate `span_id`, orphan/unknown `parent_span_id`, circular span graph, invalid timestamps/durations, unknown LLM/tool `span_id` reference, invalid token counts/cost, or exceeded submission limits |
| `500 Internal Server Error` | Generic database failure without exposing internal SQL or credentials |

### Submitting From an External Agent

1. Create a project (`POST /api/v1/projects`) and register the agent (`POST /api/v1/projects/{project_id}/agents`).
2. Record execution spans, timestamps, LLM usage, and tool invocations in memory during the agent run (using any framework).
3. At the end of the run, `POST` the JSON payload to `/api/v1/traces` with `Content-Type: application/json`.

## Current Phase Scope

Included through Phase 3A:
- Monorepo layout separating `backend/` and `frontend/`
- FastAPI app entry point, environment-based config, `/api/v1/health`, modular routing and dependencies
- SQLAlchemy 2.x models (8 tables) and Alembic migrations (`97d450612170`, `2820de76130e`)
- REST API for projects, agents, read-only trace/evaluation retrieval, and atomic trace ingestion (`POST /api/v1/traces`)
- Celery app configuration wired to `REDIS_URL` (no tasks yet)
- React + TypeScript + Vite + Tailwind CSS starter foundation
- Docker Compose configuration for local PostgreSQL and Redis

Explicitly deferred to later phases:
- Authentication & authorization / API key management
- Framework integrations (e.g., LangGraph) and Python SDK
- Evaluation engine & governance policies
- Celery background processing jobs
- Observability dashboard UI

