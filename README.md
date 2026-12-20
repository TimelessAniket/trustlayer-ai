# TrustLayer AI

**Agent Evaluation, Observability & Governance Platform**

TrustLayer AI is a production-oriented platform designed to help teams evaluate, observe, and govern AI agent systems.

> **Project Status:** Phase 1 — Project Foundation only. Authentication, AI agent workflows, evaluation logic, and dashboard features are not yet implemented.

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

## Current Phase Scope

Included in Phase 1:
- Monorepo layout separating `backend/` and `frontend/`
- FastAPI app entry point, environment-based config, `/api/v1/health`, modular routing and dependencies
- SQLAlchemy 2.0 base/session wiring and Alembic initialization (no migrations yet)
- Celery app configuration wired to `REDIS_URL` (no tasks yet)
- React + TypeScript + Vite + Tailwind CSS starter foundation
- Docker Compose configuration for local PostgreSQL and Redis

Explicitly deferred to later phases:
- Authentication & authorization
- Database schema models & migrations
- AI agent execution & LangGraph graphs
- Evaluation pipelines & governance policies
- Observability instrumentation & dashboard UI

