# TrustLayer AI — Backend Developer Guide

FastAPI backend located in `backend/`. For platform architecture and full endpoint documentation, see the [root README](../README.md) and [API Reference](../docs/api.md).

## Structure

```text
backend/
├── app/
│   ├── api/v1/endpoints/   # REST route handlers (auth, projects, memberships, agents, api_keys, traces, evaluators, evaluations, analytics, health)
│   ├── core/               # Settings (config.py), exceptions, Argon2id/JWT/API-key security primitives
│   ├── db/                 # SQLAlchemy 2.x Base & cached engine/session factory
│   ├── evaluation/         # Registry, catalog, evidence loader, scoring, engine, 13 deterministic evaluators, optional LLM judge
│   ├── models/             # ORM models (14 PostgreSQL tables)
│   ├── schemas/            # Pydantic v2 request/response contracts
│   └── services/           # Business logic & SQL query layer
├── alembic/                # Database migrations
├── tests/                  # Pytest unit & PostgreSQL integration suite
├── Dockerfile              # Multi-stage python:3.11-slim non-root runtime image
└── pyproject.toml          # Dependencies, pytest & Ruff configuration
```

## Local Setup

1. Ensure PostgreSQL 16 and Redis 7 are running (from repo root: `docker compose up -d`).
2. Ensure root `.env` exists (copy from `.env.example`) with `DATABASE_URL` and `REDIS_URL`.
3. Create and activate the virtual environment, install dependencies, migrate, and start:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

## Key Commands

```powershell
# Run migrations
alembic upgrade head

# Lint
.\.venv\Scripts\ruff.exe check app tests

# Run full test suite (uses isolated rolled-back savepoint transactions)
.\.venv\Scripts\python.exe -m pytest tests -v

# Bootstrap an owner for an existing project (if needed)
.\.venv\Scripts\python.exe scripts\bootstrap_owner.py
```

## Environment & Troubleshooting

- **Port `5432` already in use on Windows:** Root `docker-compose.yml` maps TrustLayer PostgreSQL to `127.0.0.1:5433` to avoid conflicting with native Windows PostgreSQL.
- **Production startup fails immediately:** When `APP_ENV=production`, `AUTH_JWT_SECRET_KEY` and `AUTH_API_KEY_PEPPER` must both be set to at least 32 bytes.
- **`GET /api/v1/health/ready` returns `503`:** One or both of PostgreSQL (`SELECT 1`) and Redis (`PING`) are unreachable within the 2-second bounded timeout. Verify `docker compose ps`.
- **Login returns `503`:** The Redis-backed login rate limiter fails closed when Redis is unavailable.
