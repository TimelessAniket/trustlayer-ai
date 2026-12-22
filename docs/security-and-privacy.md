# TrustLayer AI — Security, Privacy & Deployment Readiness

> **Deployment Status:** Authentication, RBAC, CSRF, Redis login rate limiting, scoped agent API keys, readiness checks, and segmented production Docker Compose (`docker-compose.prod.yml`) are implemented and verified locally. Live public deployment, external TLS ingress validation, automated backups, and data-retention purge jobs remain outstanding before hosting multi-tenant production traffic.

## Implemented API Protections

- **Request body size cap:** `RequestSizeLimitMiddleware` enforces `MAX_REQUEST_BODY_BYTES` (default `10 MiB`), rejecting oversized `Content-Length` headers and chunked streams with HTTP `413` (`{"code": "payload_too_large"}`).
- **Security response headers:** `SecurityHeadersMiddleware` sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store` on `/api/v1/*`.
- **CORS hardening:** Explicit allowlists for methods (`GET`, `POST`, `PATCH`, `DELETE`, `OPTIONS`) and headers (`Content-Type`, `Authorization`, `X-API-Key`). `allow_credentials` is automatically disabled whenever `"*"` appears in `CORS_ORIGINS`.
- **Input validation:** Strict Pydantic schemas (`extra="forbid"`), UUID path validation, bounded pagination (`1 <= limit <= 100`), finite JSON checks, and literal escaping of `%`, `_`, and `\` in SQL `LIKE` agent search queries.
- **Safe error handling:** Centralized handlers hide SQL queries, stack traces, credentials, and raw provider bodies from HTTP responses.

## Data Privacy & Redaction Defaults

- **SDK & LangGraph capture defaults:** `RedactionConfig` disables capturing inputs, outputs, tool arguments, and tool results by default (`capture_* = False`). Developers must explicitly opt in.
- **Key-based redaction:** Case-insensitive recursive redaction masks common secret keys (`api_key`, `authorization`, `password`, `secret`, `token`, `access_token`, `client_secret`) with `"[REDACTED]"` without mutating caller objects.
- **LLM judge pre-egress controls:** All 5 evidence sources (`include_inputs`, `include_outputs`, `include_tool_arguments`, `include_tool_results`, `include_span_metadata`) default to `false`. Selected content is scrubbed with key-based + pattern-based redaction, truncated to per-field (`8,000` chars) and total (`24,000` chars) budgets, and framed inside `<untrusted_trace_evidence>...</untrusted_trace_evidence>`.
- **Security evaluator redaction:** `prompt_injection_indicators` and `sensitive_data_exposure` never copy matched secret values, raw untrusted prompt snippets, or custom literal terms into explanations, metadata, or logs.
- **Free-text limitation:** Key-based and regex redaction reduce accidental exposure but **cannot guarantee** detection of every secret or personal identifier embedded in free-text strings, prompts, tool outputs, or exception messages.

## LLM Judge Provider Network Controls (`OpenAICompatibleJudgeProvider`)

- **Default disabled:** `LLM_JUDGE_ENABLED=false`; per-criterion `allow_external_llm=false`.
- **HTTPS required:** Remote HTTP endpoints are rejected. HTTP on loopback (`localhost`, `127.0.0.1`, `::1`) requires explicit `LLM_ALLOW_LOCALHOST_HTTP=true`.
- **SSRF defenses:** Blocks embedded URL credentials, query strings/fragments, non-HTTP(S) schemes, private/link-local/metadata/multicast/reserved/unspecified IP literals (including `169.254.169.254`), `metadata.google.internal`, and `*.local`/`*.internal`/`*.localhost`. Pre-connect DNS resolution check (`verify_resolved_host_ips`) rejects public-looking hostnames resolving to disallowed IPs.
- **Residual DNS-rebinding risk:** Pre-connect `socket.getaddrinfo` does not pin the resolved IP inside `httpcore`'s socket connect call, leaving a narrow TOCTOU DNS-rebinding window. For hosted deployments, restrict backend outbound egress via a dedicated proxy or firewall blocking RFC 1918 and link-local/metadata ranges.
- **Redirects disabled:** `follow_redirects=False` prevents forwarding `Authorization` headers to another host.
- **Timeouts, response cap & retries:** Enforces connect/read/write/pool timeouts, caps streamed responses at `128 KiB`, and performs **zero automatic retries** on billable POST requests.
- **Secret handling:** `Settings.llm_api_key` and `Settings.database_url` use `repr=False`; provider `__repr__` masks API keys.

## Data Retention & Cascade Deletion

- Deleting a project (`DELETE /api/v1/projects/{project_id}`) cascades cleanly through PostgreSQL `ON DELETE CASCADE` foreign keys, removing agents, traces, spans, LLM calls, tool calls, evaluation definitions, evaluation runs, and evaluation results with zero orphans.
- Deleting an evaluation definition directly is not yet exposed; historical runs retain `definition_snapshot` with `definition_id` set to `NULL` (`ON DELETE SET NULL`) if a definition row is removed.
- **Gap:** Automated time-based retention/TTL purge jobs are not implemented yet.

## Environment Settings: Local Defaults vs Hosted Deployments

Copy `.env.example` to `.env` for local development (never commit `.env` with real secrets):

| Variable | Local Default | Hosted Deployment Requirement |
|---|---|---|
| `APP_ENV` | `development` | Set to `production` |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | Restrict strictly to deployed frontend origin(s); avoid `"*"` |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` | `trustlayer` / `trustlayer` | Replace with strong unique secrets |
| `POSTGRES_PORT` | `5433` (bound to `127.0.0.1`) | Keep DB unexposed to public internet |
| `REDIS_PORT` / `REDIS_URL` | `6379` (bound to `127.0.0.1`) | Enable auth/TLS and private networking |
| `DATABASE_URL` | Local Docker PostgreSQL | Use managed TLS connection string |
| `LLM_JUDGE_ENABLED` | `false` | Leave `false` unless external evaluation is explicitly desired |
| `LLM_API_KEY` / `LLM_MODEL` | Blank | Supply via secrets manager only when judge is enabled |
| `LLM_PROVIDER` / `LLM_BASE_URL` | Commented (`openai_compatible`) | HTTPS endpoint only |
| `LLM_ALLOW_LOCALHOST_HTTP` | `false` | Keep `false` outside local development |

## Authentication, RBAC & Agent API Keys (Implemented in Phase 5A)
- **User auth:** Argon2id password hashing (`12–128` chars), short-lived HS256 JWT access tokens (`15 min`), opaque SHA-256-hashed refresh tokens with `SELECT ... FOR UPDATE` rotation and family reuse revocation, and fail-closed Redis-backed login rate limiting (`429`/`503`).
- **Project RBAC:** Explicit hierarchy `owner > admin > member > viewer` with transactional last-owner protection (`SELECT ... FOR UPDATE` on `projects`). Non-members receive `404` to prevent UUID enumeration.
- **Browser sessions & CSRF (Phase 5A.7–5A.8):** Browser clients keep the short-lived access JWT in memory only (zero `localStorage`/`sessionStorage`). The refresh token lives strictly in an `HttpOnly` cookie (`Path=/api/v1/auth`, `SameSite=lax`, `Secure=true` in production, no `Domain` attribute). Cookie-authenticated `/auth/refresh` and `/auth/logout` enforce a **signed, session-bound double-submit CSRF token** (`<nonce>.<hmac_sha256>` keyed by `AUTH_JWT_SECRET_KEY` and bound to `sha256(refresh_token)`), defeating both sibling-subdomain cookie injection and cross-session token reuse.
- **Deployment topology note:** Same-site deployments (or reverse proxy routing `/api` and frontend on one origin) should keep `SameSite=lax`. Truly cross-site deployments require HTTPS with `SameSite=none; Secure` and explicit `CORS_ORIGINS`. Never trust arbitrary `X-Forwarded-For` headers without explicit reverse-proxy configuration.
- **Scoped agent ingestion API keys:** Format `tl_<env>_<key_id>_<secret>`, stored as pepper-versioned HMAC-SHA-256 hex digests, verified with `hmac.compare_digest` via indexed `key_prefix` lookup. Plaintext key returned **once** at creation only; revoked, expired, pepper-mismatched, and invalid keys fail with generic `401`. Inactive agents reject ingestion with `403`. Keys cannot access other agents/projects, and user JWTs are not accepted on `POST /api/v1/traces`.
- **Key rotation:** Create a replacement key, update the agent's `TRUSTLAYER_API_KEY` secret, confirm `last_used_at` advances, then revoke the old key with `DELETE .../api-keys/{key_id}`.

## Required Before Hosted Deployment

1. **Global rate limiting:** Reverse-proxy/ingress rate limits on ingestion, evaluation, and public routes (in addition to Redis login throttling).
2. **TLS termination & secret management:** HTTPS everywhere, rotated DB/Redis/JWT/pepper/LLM credentials, outbound egress proxy for judge requests.
3. **Email workflows:** Invitation emails and password-reset delivery (currently `POST /projects/{id}/members` adds existing registered users directly without sending email).
4. **Backups & retention:** Automated PostgreSQL backups (`pg_dump` or managed snapshots) and TTL purge policies.

## Production Deployment Architecture (`docker-compose.prod.yml`)

> Not yet deployed or live-validated in a public hosting environment.

### Network Segmentation
- **`edge` network** (`bridge`, dedicated `${EDGE_NETWORK_SUBNET:-172.28.0.0/24}`): connects `frontend` (unprivileged Nginx `:8080`) and `backend` (`uvicorn` non-root `:8000`).
- **`data` network** (`bridge`, `internal: true`): connects `backend`, one-shot `migrate`, `postgres:16-alpine` (`postgres_data` named volume), and password-protected `redis:7-alpine`.
- `frontend` has **no** network path to PostgreSQL or Redis. Internal services publish **no** host ports.

### Required & Key Environment Variables (Names Only)
Supply via runtime secret injection (never commit `.env` or bake secrets into images):
- **Required:** `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `REDIS_PASSWORD`, `DATABASE_URL`, `REDIS_URL`, `AUTH_JWT_SECRET_KEY` (≥32 bytes), `AUTH_API_KEY_PEPPER` (≥32 bytes), `CORS_ORIGINS`, `FORWARDED_ALLOW_IPS`.
- **Optional:** `EDGE_NETWORK_SUBNET`, `FRONTEND_BIND_PORT`, `UVICORN_WORKERS`, `APP_NAME`, `APP_VERSION`, `API_V1_PREFIX`, `MAX_REQUEST_BODY_BYTES`, `AUTH_JWT_ISSUER`, `AUTH_JWT_AUDIENCE`, `AUTH_ACCESS_TOKEN_TTL_MINUTES`, `AUTH_REFRESH_TOKEN_TTL_DAYS`, `AUTH_API_KEY_PEPPER_VERSION`, `AUTH_REGISTRATION_ENABLED` (defaults `false` in prod), `AUTH_COOKIE_SAMESITE`, `LLM_JUDGE_ENABLED` (defaults `false`), `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_TIMEOUT_SECONDS`, `LLM_ALLOW_LOCALHOST_HTTP`.
- Percent-encode reserved URI characters (`@`, `:`, `/`, `?`, `#`, `%`) in passwords embedded in `DATABASE_URL` or `REDIS_URL`.

### External TLS Ingress & Proxy Trust
- External ingress terminates public HTTPS and forwards HTTP to Nginx (`:8080`).
- The external ingress **must overwrite/sanitize** incoming `X-Forwarded-Proto` and `X-Forwarded-For` headers from internet clients.
- `frontend/nginx.conf` preserves `$http_x_forwarded_proto` (falling back to `$scheme`) via a `map` block.
- Set `FORWARDED_ALLOW_IPS` to the exact trusted proxy IP or `EDGE_NETWORK_SUBNET` CIDR — never `*`.

### One-Shot Migrations, Startup & Shutdown
- `migrate` runs `alembic upgrade head` once after `postgres` is healthy; `backend` waits for `postgres` healthy, `redis` healthy, and `migrate` `service_completed_successfully`.
- `backend` readiness healthcheck probes `GET /api/v1/health/ready`; `frontend` waits for `backend` healthy.
- Start/stop: `docker compose -f docker-compose.prod.yml up -d` / `docker compose -f docker-compose.prod.yml down` (do **not** pass `-v` unless intentionally destroying `postgres_data`).
- Backups/restore: use `pg_dump` / `pg_restore` against `postgres` on a regular schedule.
