# TrustLayer AI — Frontend Developer Guide

React 19 + TypeScript + Vite + Tailwind CSS v4 observability dashboard located in `frontend/`. For platform overview, see the [root README](../README.md).

## Structure

```text
frontend/
├── src/
│   ├── components/
│   │   ├── agents/         # AgentFormModal, DeleteAgentModal
│   │   ├── charts/         # Lightweight SVG/CSS trend charts
│   │   ├── evaluations/    # DefinitionCreateModal, RunEvaluationModal, EvaluationRunDetailModal
│   │   ├── layout/         # AppShell, Sidebar, TopBar, ProjectSwitcher, PageHeader
│   │   ├── settings/       # GeneralSettingsTab, MembersTab, ApiKeysTab (one-time secret modal)
│   │   ├── traces/         # SpanTree, SpanTreeNode, SpanTimelineBar, LLMCallsTable, ToolCallsTable
│   │   └── ui/             # Reusable primitives (Button, Card, DataTable, Modal, Tabs, ErrorBoundary, MetricCard, etc.)
│   ├── context/            # AuthContext (in-memory access JWT, silent cookie refresh)
│   ├── hooks/              # useAuth
│   ├── lib/                # History API router (parseRoute, sanitizeRedirectPath)
│   ├── pages/              # LoginPage, RegisterPage, DashboardPage, OverviewPage, TraceExplorerPage, TraceDetailPage, EvaluationsPage, AgentsPage, ProjectSettingsPage
│   ├── services/           # Typed API clients (api.ts + per-domain services with AbortSignal support)
│   ├── types/              # TypeScript contracts mirroring backend Pydantic schemas
│   └── test/               # Vitest + Testing Library suites
├── Dockerfile              # Multi-stage node:22-alpine -> nginxinc/nginx-unprivileged:1.27-alpine
└── nginx.conf              # Same-origin /api/ proxy, X-Forwarded-Proto map, SPA fallback
```

## Local Setup

```powershell
cd frontend
npm ci
npm run dev
```

On Windows PowerShell with restricted script execution policies, use `npm.cmd` and `npx.cmd`.

The dev server runs on `http://localhost:5173` and proxies `/api` requests to `http://localhost:8000` (configured in `vite.config.ts`) so `HttpOnly` refresh cookies remain cleanly same-origin.

## Key Commands

```powershell
npm.cmd test                # Run Vitest suite
npx.cmd tsc --noEmit        # TypeScript check
npm.cmd run build           # Type-check & build production bundle to dist/
npm.cmd run preview         # Preview built dist/ locally
```

## Authentication & Security Notes

- Access JWTs live **strictly in module memory** (`src/services/api.ts`) — never in `localStorage` or `sessionStorage`.
- Refresh tokens live in `HttpOnly` cookies managed by the backend; cookie-authenticated refresh/logout calls send the signed `X-CSRF-Token` header.
- Newly created agent API keys are displayed once inside a dedicated modal and cleared from React state immediately on close or unmount.

## Troubleshooting

- **API calls return `502`/`ECONNREFUSED` in dev:** Confirm the FastAPI backend is running on `http://127.0.0.1:8000`.
- **Deep links return `404` in production:** Ensure your static host or Nginx uses `try_files $uri $uri/ /index.html;` (already configured in `frontend/nginx.conf`).
