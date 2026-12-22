import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import type {
  ProjectAgentsMetrics,
  ProjectAnalyticsSummary,
  ProjectAnalyticsTrends,
} from "../types/analytics";
import type { Project, User } from "../types/auth";

const SAMPLE_USER: User = {
  id: "11111111-1111-1111-1111-111111111111",
  email: "alice@example.com",
  full_name: "Alice Example",
  is_active: true,
  last_login_at: "2026-12-21T10:00:00Z",
  created_at: "2026-12-21T09:00:00Z",
  updated_at: "2026-12-21T10:00:00Z",
};

const PROJECT: Project = {
  id: "22222222-2222-2222-2222-222222222222",
  name: "Analytics Workspace",
  description: "Overview test project",
  current_user_role: "viewer",
  created_at: "2026-12-21T09:00:00Z",
  updated_at: "2026-12-21T09:00:00Z",
};

const SUMMARY: ProjectAnalyticsSummary = {
  project_id: PROJECT.id,
  agent_id: null,
  start_from: null,
  start_to: null,
  traces: {
    total: 10,
    completed: 8,
    failed: 1,
    running: 1,
    terminal_count: 9,
    success_rate: "0.8889",
  },
  latency_ms: {
    sample_count: 9,
    avg: 1200,
    p50: 950,
    p95: 2500,
  },
  tokens: {
    llm_call_count: 10,
    input_tokens: 1500,
    output_tokens: 500,
    total_tokens: 2000,
  },
  cost: {
    total_estimated_cost: "0.015000",
    priced_call_count: 8,
    total_call_count: 10,
  },
  tool_calls: {
    total: 5,
    completed: 4,
    failed: 1,
    running: 0,
    terminal_count: 5,
    failure_rate: "0.2000",
  },
  evaluations: {
    run_count: 6,
    scored_run_count: 4,
    avg_overall_score: "0.8500",
  },
};

const TRENDS: ProjectAnalyticsTrends = {
  project_id: PROJECT.id,
  agent_id: null,
  bucket: "day",
  start_from: null,
  start_to: null,
  items: [
    {
      bucket_start: "2026-12-20T00:00:00Z",
      trace_count: 4,
      completed_count: 3,
      failed_count: 1,
      running_count: 0,
      avg_latency_ms: 1100,
      total_tokens: 900,
      total_estimated_cost: "0.005000",
      priced_call_count: 3,
      avg_overall_score: "0.8000",
      scored_run_count: 2,
    },
    {
      bucket_start: "2026-12-21T00:00:00Z",
      trace_count: 6,
      completed_count: 5,
      failed_count: 0,
      running_count: 1,
      avg_latency_ms: 1280,
      total_tokens: 1100,
      total_estimated_cost: "0.010000",
      priced_call_count: 5,
      avg_overall_score: "0.9000",
      scored_run_count: 2,
    },
  ],
};

const AGENT_METRICS: ProjectAgentsMetrics = {
  project_id: PROJECT.id,
  start_from: null,
  start_to: null,
  items: [
    {
      agent_id: "agent-1",
      agent_name: "Support Bot",
      framework: "langgraph",
      is_active: true,
      trace_count: 10,
      completed_count: 8,
      failed_count: 1,
      running_count: 1,
      avg_latency_ms: 1200,
      last_trace_at: "2026-12-21T12:00:00Z",
    },
    {
      agent_id: "agent-2",
      agent_name: "Idle Bot",
      framework: "custom",
      is_active: true,
      trace_count: 0,
      completed_count: 0,
      failed_count: 0,
      running_count: 0,
      avg_latency_ms: null,
      last_trace_at: null,
    },
  ],
};

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Dashboard analytics integration", () => {
  it("renders KPI cards with honest coverage, trend charts, agent table, and handles filters", async () => {
    document.cookie = "trustlayer_csrf_token=nonce.sig; Path=/";
    window.history.replaceState({}, "", `/projects/${PROJECT.id}/overview`);

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "jwt", token_type: "bearer", expires_in: 900 });
      }
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(SAMPLE_USER);
      if (url.includes("/api/v1/projects?")) {
        return jsonResponse({ items: [PROJECT], total: 1, limit: 50, offset: 0 });
      }
      if (url.includes("/analytics/summary")) return jsonResponse(SUMMARY);
      if (url.includes("/analytics/trends")) return jsonResponse(TRENDS);
      if (url.includes("/agents/metrics")) return jsonResponse(AGENT_METRICS);
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("0.015000")).toBeInTheDocument();
    });

    expect(screen.getByText("88.9%")).toBeInTheDocument();
    expect(screen.getByText("8 / 10 calls priced")).toBeInTheDocument();
    expect(screen.getByText("4 / 6 runs scored")).toBeInTheDocument();
    expect(screen.getByText("0.8500")).toBeInTheDocument();
    expect(screen.getByText("20.0%")).toBeInTheDocument();
    const agentTable = within(screen.getByRole("table", { name: /agent performance/i }));
    expect(agentTable.getByText("Idle Bot")).toBeInTheDocument();
    expect(screen.queryByText("$0.015000")).not.toBeInTheDocument();

    // All 4 charts render
    expect(screen.getByRole("img", { name: /trace volume chart/i })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /average latency trend/i })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /token usage chart/i })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /average evaluation score trend/i })).toBeInTheDocument();

    // Switch date range to 24 hours -> requests bucket=hour
    fireEvent.click(screen.getByRole("button", { name: /24 hours/i }));
    await waitFor(() => {
      const urls = fetchMock.mock.calls.map((c) => String(c[0]));
      expect(urls.some((u) => u.includes("bucket=hour"))).toBe(true);
    });

    // Filter by agent
    fireEvent.change(screen.getByLabelText(/filter by agent/i), {
      target: { value: "agent-1" },
    });
    await waitFor(() => {
      const urls = fetchMock.mock.calls.map((c) => String(c[0]));
      expect(urls.some((u) => u.includes("agent_id=agent-1"))).toBe(true);
    });
  });

  it("renders empty state when project has zero traces and error banner on failure", async () => {
    document.cookie = "trustlayer_csrf_token=nonce.sig; Path=/";
    window.history.replaceState({}, "", `/projects/${PROJECT.id}/overview`);

    const emptySummary: ProjectAnalyticsSummary = {
      ...SUMMARY,
      traces: { total: 0, completed: 0, failed: 0, running: 0, terminal_count: 0, success_rate: null },
      latency_ms: { sample_count: 0, avg: null, p50: null, p95: null },
      tokens: { llm_call_count: 0, input_tokens: 0, output_tokens: 0, total_tokens: 0 },
      cost: { total_estimated_cost: null, priced_call_count: 0, total_call_count: 0 },
      tool_calls: { total: 0, completed: 0, failed: 0, running: 0, terminal_count: 0, failure_rate: null },
      evaluations: { run_count: 0, scored_run_count: 0, avg_overall_score: null },
    };

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "jwt", token_type: "bearer", expires_in: 900 });
      }
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(SAMPLE_USER);
      if (url.includes("/api/v1/projects?")) {
        return jsonResponse({ items: [PROJECT], total: 1, limit: 50, offset: 0 });
      }
      if (url.includes("/analytics/summary")) return jsonResponse(emptySummary);
      if (url.includes("/analytics/trends")) {
        return jsonResponse({ ...TRENDS, items: [] });
      }
      if (url.includes("/agents/metrics")) {
        return jsonResponse({ ...AGENT_METRICS, items: [] });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText(/no traces in the selected range/i)).toBeInTheDocument();
    });
    expect(screen.queryByText("$0.00")).not.toBeInTheDocument();

    // Error state + retry
    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/analytics/")) return jsonResponse({ detail: "Boom" }, 500);
      if (url.includes("/agents/metrics")) return jsonResponse({ detail: "Boom" }, 500);
      return jsonResponse({ detail: "Not found" }, 404);
    });
    fireEvent.click(screen.getByRole("button", { name: /refresh/i }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/unable to load analytics/i);
    });
  });
});
