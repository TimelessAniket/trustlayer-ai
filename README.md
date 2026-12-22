# TrustLayer AI

**Agent Evaluation, Observability & Governance Platform**

TrustLayer AI helps engineering teams observe, evaluate, and govern AI agent systems across any framework. It captures structured execution traces (spans, LLM calls, and tool calls), manages multi-user workspaces with project-scoped RBAC and scoped agent API keys, runs 13 deterministic evaluators plus an optional consent-gated LLM-as-judge, and presents SQL-aggregated analytics in a React observability dashboard.

> **Project Status:** Phase 6.7 complete in local repository — FastAPI backend, PostgreSQL 16 schema & Alembic migrations, Redis 7 rate limiting, authentication & RBAC, scoped agent API keys, trace ingestion & exploration, evaluator catalog & evaluation engine, SQL-aggregated analytics APIs, React + TypeScript + Tailwind CSS dashboard, standalone Python SDK (`sdk/`), optional LangGraph integration (`integrations/langgraph/`), production Dockerfiles/Compose, and GitHub Actions CI are implemented and verified.
>
> **Outstanding before public deployment:** Live container build/deployment validation, TLS ingress provisioning with exact `FORWARDED_ALLOW_IPS` configuration, managed database backups, automated data-retention purge jobs, live browser visual QA across viewports, and PyPI package publishing.

## Architecture

```mermaid
flowchart LR
    subgraph Agents["Instrumented AI Agents"]
        Custom["Custom Python Agent"]
        LG["LangGraph Agent"]
        LGWrap["trustlayer-langgraph"]
        SDK["trustlayer SDK\n(sync / async httpx)"]
        Custom --> SDK
        LG --> LGWrap --> SDK
    end

    subgraph Edge["Edge Network"]
        Browser["Browser User"]
        Ingress["External TLS Ingress\n(sanitizes forwarded headers)"]
        Nginx["Frontend / Nginx (:8080)\nReact + TS + Tailwind SPA"]
        Browser -->|HTTPS| Ingress -->|HTTP| Nginx
    end

    subgraph Data["Data Network (internal: true)"]
        API["FastAPI Backend (:8000)\nAuth, RBAC, Traces, Evals, Analytics"]
        PG["PostgreSQL 16"]
        Redis["Redis 7\n(login rate limiter)"]
        API --> PG
        API --> Redis
    end

    SDK -->|"POST /api/v1/traces\n(X-API-Key)"| Ingress
    Nginx -->|"proxy /api/"| API
    API -.->|"optional, consent-gated"| LLM["OpenAI-Compatible LLM Judge\n(disabled by default)"]
```

## Key Capabilities

- **Authentication & Project RBAC:** Argon2id password hashing, short-lived HS256 JWT access tokens held in browser memory only, opaque rotated refresh tokens in `HttpOnly` cookies with reuse detection, signed session-bound double-submit CSRF tokens, Redis fail-closed login rate limiting, and `owner > admin > member > viewer` project roles with last-owner protection.
- **Agent Management & Scoped API Keys:** Project-scoped agent registry with search/framework/status filters, soft activation/deactivation, and HMAC-SHA-256 ingestion keys (`tl_<env>_<key_id>_<secret>`) displayed once at creation and strictly scoped to `(project_id, agent_id)`.
- **Trace Ingestion & Explorer:** Atomic single-transaction ingestion (`POST /api/v1/traces`), filterable/sortable/paginated Trace Explorer, nested span tree with pure CSS relative timeline, paginated LLM & tool calls tables, honest nullable cost/latency handling (`—`), and collapsed-by-default privacy-aware Raw I/O viewer.
- **Evaluator Catalog & Evaluation Engine:** Authenticated catalog (`GET /api/v1/evaluators`) exposing 13 deterministic evaluators across `task_completion`, `response_correctness`, `tool_accuracy`, and `security`, plus optional consent-gated `llm_judge`, immutable versioned definitions, synchronous execution with idempotency, `Decimal` scoring, and frozen `definition_snapshot`s.
- **Analytics Dashboard:** SQL-aggregated project KPIs (`summary`), UTC time-bucketed trends (`trends`), and per-agent rollups (`agents/metrics`) with zero Cartesian join duplication, PostgreSQL `percentile_cont` P50/P95 latency, lightweight SVG/CSS charts, `AbortController` request cancellation, and React Error Boundary isolation.
- **Standalone SDK & Optional LangGraph Integration:** Zero backend/framework coupling in `sdk/`; automatic `invoke()`, `ainvoke()`, `stream()`, `astream()`, and `astream_events(version="v2")` instrumentation in `integrations/langgraph/`.

## Technology Stack

- **Backend (`backend/`):** Python 3.11+, FastAPI, SQLAlchemy 2.x, PostgreSQL 16, Alembic, Pydantic, Redis 7, `httpx`, `argon2-cffi`, `PyJWT`, Celery (skeleton only)
- **Frontend (`frontend/`):** React 19, TypeScript 5.8, Vite 6, Tailwind CSS 4, Vitest, Testing Library
- **SDK (`sdk/`):** Python 3.11+, `httpx` only
- **LangGraph Integration (`integrations/langgraph/`):** Python 3.11+, `trustlayer`, `langgraph>=0.6.0,<0.7.0`, `langchain-core>=1.9.0,<2.0.0`
- **Infrastructure:** Multi-stage Dockerfiles, `docker-compose.yml` (dev), `docker-compose.prod.yml` (prod), Nginx unprivileged reverse proxy, GitHub Actions CI

## Repository Structure

```text
trustlayer-ai/
├── .env.example                 # Local environment variable placeholders
├── .github/workflows/ci.yml     # CI: backend, SDK, LangGraph, and frontend checks
├── docker-compose.yml           # Local dev PostgreSQL 16 (5433) & Redis 7 (6379)
├── docker-compose.prod.yml      # Production Compose (edge/data segmented networks)
├── docs/
│   ├── api.md                   # Complete REST API reference (/api/v1)
│   ├── evaluations.md           # Evaluation engine, evaluators, scoring & judge guide
│   └── security-and-privacy.md  # Security, auth, privacy & production deployment guide
├── backend/                     # FastAPI API, models, Alembic, evaluation & analytics
│   ├── Dockerfile & .dockerignore
│   └── README.md
├── frontend/                    # React + TypeScript + Vite + Tailwind CSS dashboard
│   ├── Dockerfile, nginx.conf & .dockerignore
│   └── README.md
├── sdk/                         # Standalone Python SDK (trustlayer)
└── integrations/langgraph/      # Optional LangGraph integration (trustlayer-langgraph)
```

## Documentation

- **[Backend REST API Reference](docs/api.md)** — all `/api/v1` endpoints including auth, RBAC, API keys, traces, evaluator catalog, evaluations, analytics, and health/readiness.
- **[Evaluation Engine Guide](docs/evaluations.md)** — all 13 deterministic evaluators, optional LLM judge, categories, scoring, null handling, and snapshots.
- **[Security, Privacy & Production Deployment Guide](docs/security-and-privacy.md)** — auth/CSRF/RBAC, privacy defaults, SSRF defenses, `docker-compose.prod.yml`, required env vars, TLS ingress, `FORWARDED_ALLOW_IPS`, `EDGE_NETWORK_SUBNET`, and backup/restore notes.
- **[Backend Developer Guide](backend/README.md)** — local setup, migrations, tests, and troubleshooting.
- **[Frontend Developer Guide](frontend/README.md)** — local setup, routing, tests, and production build.
- **[Python SDK README](sdk/README.md)** — local install, sync/async clients, nested spans, and API-key forwarding.
- **[LangGraph Integration README](integrations/langgraph/README.md)** — local install, graph wrapping, streaming, and privacy defaults.

## Quick Start (Local Development — Windows PowerShell)

```powershell
# 1. Environment
Copy-Item .env.example .env

# 2. Start PostgreSQL 16 (127.0.0.1:5433) and Redis 7 (127.0.0.1:6379)
docker compose up -d

# 3. Backend (see backend/README.md)
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 4. Frontend (new terminal, see frontend/README.md)
cd frontend
npm ci
npm run dev
```

On macOS/Linux, activate Python with `source .venv/bin/activate`.

- **Frontend:** `http://localhost:5173` (proxies `/api` to `http://localhost:8000`)
- **API Liveness:** `GET http://127.0.0.1:8000/api/v1/health`
- **API Readiness:** `GET http://127.0.0.1:8000/api/v1/health/ready`
- **OpenAPI Docs:** `http://127.0.0.1:8000/docs`

## Testing & CI

Automated GitHub Actions CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs on pushes and pull requests to `main`:
- **Backend:** ephemeral PostgreSQL 16 + Redis 7 services, `alembic upgrade head`, `ruff check app tests`, `pytest tests -v`.
- **SDK & LangGraph:** `ruff check src tests` and `pytest tests -v` for both packages.
- **Frontend:** `npm ci`, `npm test` (Vitest), `npx tsc --noEmit`, `npm run build`.

Local verification commands:

```powershell
# Backend (requires local Docker Postgres & Redis running)
backend\.venv\Scripts\ruff.exe check backend\app backend\tests
backend\.venv\Scripts\python.exe -m pytest backend/tests -v

# SDK
backend\.venv\Scripts\python.exe -m pytest sdk/tests -q
backend\.venv\Scripts\ruff.exe check sdk/src sdk/tests

# LangGraph
$env:PYTHONPATH = "sdk\src;integrations\langgraph\src"
backend\.venv\Scripts\python.exe -m pytest integrations/langgraph/tests -q
backend\.venv\Scripts\ruff.exe check integrations/langgraph/src integrations/langgraph/tests

# Frontend
Set-Location frontend
npm.cmd test
npx.cmd tsc --noEmit
npm.cmd run build
```

## Production Infrastructure Overview

`docker-compose.prod.yml` defines a segmented production stack (not yet deployed or live-validated):
- `edge` network (dedicated `${EDGE_NETWORK_SUBNET:-172.28.0.0/24}`): `frontend` (unprivileged Nginx `:8080`) ↔ `backend` (`uvicorn` non-root `:8000`).
- `data` network (`internal: true`): `backend`, one-shot `migrate` (`alembic upgrade head`) ↔ `postgres:16-alpine` (named volume) and password-protected `redis:7-alpine`.
- Public HTTPS terminates at an external ingress/load balancer; see [docs/security-and-privacy.md](docs/security-and-privacy.md) for required environment variables, proxy header sanitization, `FORWARDED_ALLOW_IPS`, and backup/restore notes.
