# TrustLayer AI — Backend REST API Reference

Base URL (local development): `http://127.0.0.1:8000/api/v1`

Interactive OpenAPI schema (when backend is running): `http://127.0.0.1:8000/docs`

> **Authentication & Authorization (Phase 5A):**
> - User/workspace endpoints require `Authorization: Bearer <access_token>` (HS256 JWT issued by `/api/v1/auth/login` or `/api/v1/auth/refresh`) and enforce project-scoped RBAC (`owner > admin > member > viewer`). Non-members receive `404 Not Found`; insufficient role returns `403 Forbidden`.
> - Browser sessions (`X-Client-Type: browser`) store the refresh token in an `HttpOnly` cookie (`trustlayer_refresh_token`, `Path=/api/v1/auth`, `SameSite=Lax`, `Secure=true` in production) and protect cookie-authenticated `/auth/refresh` and `/auth/logout` with a **signed, session-bound double-submit CSRF token** (`trustlayer_csrf_token` cookie + `X-CSRF-Token` header). Refresh tokens are never returned in browser JSON responses.
> - Trace ingestion (`POST /api/v1/traces`) requires a **scoped agent API key** sent via `X-API-Key: <api_key>` (user JWTs are **not** accepted on ingestion).
> - Public endpoints: `GET /api/v1/health`, `GET /api/v1/health/ready`, `POST /api/v1/auth/register` (when `AUTH_REGISTRATION_ENABLED=true`), `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/logout`.

## Common Conventions

### Pagination & Limits
List endpoints return `PaginatedResponse[T]`:

```json
{
  "items": [],
  "total": 0,
  "limit": 20,
  "offset": 0
}
```

- `limit`: integer `1..100` (default `20`).
- `offset`: integer `>= 0` (default `0`).

### Error Responses
Domain and server errors return consistent JSON (`ErrorResponse`):

```json
{
  "detail": "Project '...' not found.",
  "code": "not_found"
}
```

| HTTP Status | `code` | Meaning |
|---|---|---|
| `404` | `not_found` | Requested project, agent, trace, definition, or evaluation run does not exist |
| `409` | `conflict` / `integrity_error` | Duplicate `(agent_id, external_trace_id)`, duplicate `(project_id, name, version)`, reused `idempotency_key` with a different definition, or DB integrity conflict |
| `413` | `payload_too_large` | Request body exceeded `MAX_REQUEST_BODY_BYTES` (default `10 MiB`) |
| `422` | `validation_error` *(or FastAPI schema error)* | Invalid payload, unknown field (`extra="forbid"`), project/agent mismatch, inactive definition, unknown evaluator type, invalid category, invalid params, or unsafe judge provider config |
| `500` | `database_error` | Generic database error without SQL or credential leakage |

---

## Health

### `GET /api/v1/health`
Reports API process liveness only (does **not** probe PostgreSQL or Redis connectivity).

```json
{
  "status": "ok",
  "service": "trustlayer-ai-api",
  "environment": "development",
  "version": "0.1.0"
}
```

### `GET /api/v1/health/ready`
Verifies PostgreSQL (`SELECT 1` with 2-second `statement_timeout`) and Redis (`PING` with 2-second socket timeouts) connectivity. Connections and Redis clients are closed reliably. Never exposes connection strings, hostnames, credentials, or raw exceptions.

- `200 OK`: `{"status": "ready", "checks": {"database": "ok", "redis": "ok"}}`
- `503 Service Unavailable`: `{"status": "not_ready", "checks": {"database": "ok"|"unavailable", "redis": "ok"|"unavailable"}}`

---

## Projects

- `POST /api/v1/projects` (`201 Created`)
  - Body: `{"name": "Support Agents", "description": "Optional workspace note"}` (`name` required, non-empty, max `255`).
- `GET /api/v1/projects` (`200 OK`)
  - Paginated list ordered newest first.
- `GET /api/v1/projects/{project_id}` (`200 OK` | `404`)
- `PATCH /api/v1/projects/{project_id}` (`admin` or `owner`, `200 OK` | `403` | `404` | `422`)
  - Partial update for `name` and/or `description`. Response includes the caller's authoritative `current_user_role`.
- `DELETE /api/v1/projects/{project_id}` (`204 No Content` | `404`)
  - Cascades deletion to agents, traces, spans, LLM calls, tool calls, evaluation definitions, evaluation runs, and evaluation results.

---

## Agents

- `POST /api/v1/projects/{project_id}/agents` (`201 Created` | `404` | `422`)
  - Body: `name` (required), `description` (optional), `framework` (default `"custom"`, matches `^[a-z][a-z0-9_-]{0,63}$`), `configuration` (JSON object, do not store secrets), `is_active` (default `true`).
- `GET /api/v1/projects/{project_id}/agents` (`200 OK` | `404`)
  - Filters: `framework`, `is_active`, `search` (wildcards `%`, `_`, `\` are escaped literally), `limit`, `offset`.
  - Defers `configuration` JSONB for lightweight list queries.
- `GET /api/v1/agents/{agent_id}` (`200 OK` | `404`)
- `PATCH /api/v1/agents/{agent_id}` (`200 OK` | `404` | `422`)
  - Partial update for `name`, `description`, `framework`, `configuration`.
- `PATCH /api/v1/agents/{agent_id}/status` (`200 OK` | `404` | `422`)
  - Body: `{"is_active": false}`.
- `DELETE /api/v1/agents/{agent_id}` (`204 No Content` | `404`)
  - Cascades deletion to the agent's traces, spans, calls, agent-scoped definitions, runs, and results.

---

### Agent API Keys (`Authorization: Bearer <jwt>`)
Keys are strictly scoped to one `(project_id, agent_id)` pair, stored as pepper-versioned HMAC-SHA-256 digests, and shown **once** at creation:

- `POST /api/v1/projects/{project_id}/agents/{agent_id}/api-keys` (`admin` or `owner`, `201 Created`) — body: `{"name": "prod-ingest", "expires_at": "2027-01-01T00:00:00Z"}` (`expires_at` optional, timezone-aware future timestamp). Returns metadata + one-time `api_key` (`tl_<env>_<key_id>_<secret>`).
- `GET /api/v1/projects/{project_id}/agents/{agent_id}/api-keys` (`viewer` or above, `200 OK`) — paginated metadata only (`key_prefix`, `expires_at`, `revoked_at`, `last_used_at`; never returns raw key or hash).
- `DELETE /api/v1/projects/{project_id}/agents/{agent_id}/api-keys/{key_id}` (`admin` or `owner`, `204 No Content`) — idempotently revokes the key.

---

## Traces

### `POST /api/v1/traces` (`201 Created` | `401` | `403` | `404` | `409` | `422`)
Requires `X-API-Key: <agent-api-key>` matching the exact `project_id` and `agent_id` in the payload (missing/malformed/unknown/wrong-secret/revoked/expired/pepper-mismatched keys return `401`; inactive agents or scope mismatches return `403`).

Atomically ingests one framework-neutral trace with spans, LLM calls, and tool calls in a single PostgreSQL transaction.

- Limits: max `500` spans, `500` LLM calls, `500` tool calls, max span depth `64`.
- Duplicate protection: `(agent_id, external_trace_id)` is unique when `external_trace_id` is non-null (`409 Conflict`).
- Timestamps must be timezone-aware ISO 8601 strings.
- Returns `id`, `project_id`, `agent_id`, `external_trace_id`, `status`, `span_count`, `llm_call_count`, `tool_call_count`, `span_id_map`, and `created_at`.

Example request:

```json
{
  "project_id": "11111111-1111-1111-1111-111111111111",
  "agent_id": "22222222-2222-2222-2222-222222222222",
  "external_trace_id": "support-run-001",
  "status": "completed",
  "input_data": { "query": "Where is order ORD-42?" },
  "output_data": { "answer": "Order ORD-42 has shipped." },
  "start_time": "2026-12-21T10:00:00Z",
  "end_time": "2026-12-21T10:00:00.850Z",
  "spans": [
    {
      "span_id": "root",
      "parent_span_id": null,
      "name": "agent",
      "span_type": "agent",
      "status": "completed",
      "metadata": { "framework": "custom" },
      "start_time": "2026-12-21T10:00:00Z",
      "end_time": "2026-12-21T10:00:00.850Z"
    }
  ],
  "llm_calls": [],
  "tool_calls": []
}
```

### Trace Retrieval Endpoints (Read-Only)
- `GET /api/v1/traces` — filters: `agent_id`, `project_id`, `status` (`running` | `completed` | `failed`), `start_from`, `start_to`, `sort_by` (`created_at` | `start_time`), `sort_order` (`asc` | `desc`), `limit`, `offset`. Omits `input_data`/`output_data` JSONB for lightweight list responses.
- `GET /api/v1/traces/{trace_id}` — full trace detail including `input_data`, `output_data`, `span_count`, `evaluation_run_count`.
- `GET /api/v1/traces/{trace_id}/spans` — `TraceSpansResponse` (`trace_id`, `total`, `items` hierarchical span tree with nested `children`).
- `GET /api/v1/traces/{trace_id}/llm-calls` — paginated LLM calls.
- `GET /api/v1/traces/{trace_id}/tool-calls` — paginated tool calls.

---

## Evaluation Definitions (Immutable Versions)

Definitions are versioned and **immutable after creation** — there is no `PUT` or general `PATCH` endpoint for editing `criteria`, `name`, or `version`. To change criteria, create a new version.

### `POST /api/v1/projects/{project_id}/evaluation-definitions` (`201 Created` | `404` | `409` | `422`)
Validates:
- `project_id` exists (`404`).
- Optional `agent_id` exists (`404`) and belongs to `project_id` (`422`).
- `(project_id, name, version)` is unique (`409`).
- Every criterion `metric_name` is unique within the definition (`422`).
- Every criterion `type` is known and its `params` pass evaluator validation (`422`).
- Deterministic evaluators match their canonical `category` (`422`); `llm_judge` may target any supported category.

Example request:

```json
{
  "agent_id": "22222222-2222-2222-2222-222222222222",
  "name": "Order Support Suite",
  "version": "1.0.0",
  "description": "Deterministic checks for support agent traces",
  "criteria": [
    {
      "type": "trace_execution_success",
      "metric_name": "exec_ok",
      "category": "task_completion",
      "params": {}
    },
    {
      "type": "required_phrases",
      "metric_name": "order_phrases",
      "category": "response_correctness",
      "params": { "phrases": ["ORD-42", "shipped"], "output_path": "answer" },
      "weight": "2.0"
    },
    {
      "type": "sensitive_data_exposure",
      "metric_name": "secret_scan",
      "category": "security",
      "params": { "severity": "critical" }
    }
  ]
}
```

### Other Definition Endpoints
- `GET /api/v1/projects/{project_id}/evaluation-definitions` (`200 OK` | `404`) — paginated summaries with `criterion_count`; filters: `agent_id`, `is_active`, `name`, `limit`, `offset`.
- `GET /api/v1/evaluation-definitions/{definition_id}` (`200 OK` | `404`) — full definition including `criteria`.
- `PATCH /api/v1/evaluation-definitions/{definition_id}/status` (`200 OK` | `404` | `422`) — body strictly `{"is_active": false}` (`extra="forbid"`).

---

## Evaluations

### `POST /api/v1/evaluations` (`201 Created` | `200 OK` replay | `404` | `409` | `422`)
Synchronously executes an active persisted evaluation definition against a trace and persists `EvaluationRun` + all `EvaluationResult` rows atomically.

Request body:

```json
{
  "trace_id": "33333333-3333-3333-3333-333333333333",
  "definition_id": "44444444-4444-4444-4444-444444444444",
  "idempotency_key": "eval-support-run-001-v1"
}
```

**Idempotency behavior:**
- Exact replay (same `trace_id`, `definition_id`, and `idempotency_key`) returns **`200 OK`** with the previously persisted run without re-executing evaluators—even if the definition was subsequently deactivated.
- Reusing the same `idempotency_key` for the same `trace_id` with a **different** `definition_id` returns **`409 Conflict`**.
- New evaluations (no key or a new key) targeting an inactive definition return **`422`**.
- Note: Direct Python calls to `EvaluationEngine.evaluate_trace(...)` check `is_active` first and raise `ConflictError` on duplicate `(trace_id, idempotency_key)`.

### Evaluation Retrieval Endpoints
- `GET /api/v1/evaluations` (`200 OK`) — paginated `EvaluationRunSummaryResponse`; filters: `trace_id`, `project_id`, `agent_id`, `definition_id`, `status` (`pending` | `running` | `completed` | `failed`), `metric_name`, `passed`, `created_from`, `created_to`, `sort_order` (`asc` | `desc`), `limit`, `offset`.
- `GET /api/v1/evaluations/{evaluation_run_id}` (`200 OK` | `404`) — full `EvaluationRunDetailResponse` including `definition_snapshot` (`criteria`, `evaluator_versions`, `include_warnings`), `category_scores`, `overall_score`, and ordered `results`.
- `GET /api/v1/evaluations/{evaluation_run_id}/results` (`200 OK` | `404`) — paginated `EvaluationResultResponse`; filters: `metric_name`, `passed`, `status` (`passed` | `failed` | `warning` | `skipped` | `error`), `category`, `limit`, `offset`.


---

## Evaluator Catalog (`Authorization: Bearer <jwt>`)

### `GET /api/v1/evaluators` (`200 OK` | `401`)
Returns authoritative metadata for all 13 deterministic evaluators plus the optional `llm_judge` (`total: 14`):
- `evaluator_type`, `version`, `category`, `allows_any_category`, `supported_categories`
- `is_deterministic`, `is_optional`, `available`
- `description`, `required_evidence`, and `params_schema` (generated directly from Pydantic `*Params.model_json_schema()`)
- `llm_judge.available` is `true` only when `LLM_JUDGE_ENABLED=true` and both `LLM_API_KEY` and `LLM_MODEL` are non-empty. Never exposes secrets, model names, or provider URLs.

---

## Evaluation Definition Agent Filtering

`GET /api/v1/projects/{project_id}/evaluation-definitions?agent_id=<uuid>` validates that `agent_id` exists and belongs to `project_id`; missing or cross-project agents return `404 Not Found`.

---

## Analytics (`Authorization: Bearer <jwt>`, `viewer` or above)

All analytics endpoints aggregate strictly in PostgreSQL (separate queries scoped to a shared `filtered_traces` subquery to avoid Cartesian join duplication), reject naive timestamps and reversed date ranges (`start_from > start_to`) with `422`, and return `404` for inaccessible projects or missing/foreign `agent_id`.

### `GET /api/v1/projects/{project_id}/analytics/summary`
Query parameters: `agent_id?: UUID`, `start_from?: datetime`, `start_to?: datetime`.

Returns:
- `traces`: `total`, `completed`, `failed`, `running`, `terminal_count`, `success_rate` (`completed / (completed + failed)`, `null` if zero)
- `latency_ms`: `sample_count`, `avg`, `p50`, `p95` (PostgreSQL `percentile_cont`, `null` if no samples)
- `tokens`: `llm_call_count`, `input_tokens`, `output_tokens`, `total_tokens`
- `cost`: `total_estimated_cost` (`null` if zero priced calls; no implied currency), `priced_call_count`, `total_call_count`
- `tool_calls`: `total`, `completed`, `failed`, `running`, `terminal_count`, `failure_rate` (`null` if zero)
- `evaluations`: `run_count`, `scored_run_count`, `avg_overall_score` (`null` if zero scored runs)

### `GET /api/v1/projects/{project_id}/analytics/trends`
Query parameters: `bucket: "hour" | "day" = "day"`, `agent_id?: UUID`, `start_from?: datetime`, `start_to?: datetime`.

Returns ordered, populated UTC time buckets (`items[]`) with `bucket_start`, `trace_count`, `completed_count`, `failed_count`, `running_count`, `avg_latency_ms`, `total_tokens`, `total_estimated_cost`, `priced_call_count`, `avg_overall_score`, and `scored_run_count`. Does not generate unbounded zero-filled ranges.

### `GET /api/v1/projects/{project_id}/agents/metrics`
Query parameters: `start_from?: datetime`, `start_to?: datetime`.

Returns every agent in the project (including zero-trace agents) with `agent_id`, `agent_name`, `framework`, `is_active`, `trace_count`, `completed_count`, `failed_count`, `running_count`, `avg_latency_ms`, and `last_trace_at`.
