import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TraceDetailPage } from "../pages/TraceDetailPage";
import { TraceExplorerPage } from "../pages/TraceExplorerPage";
import type { AgentSummary } from "../types/agent";
import type { EvaluationRunSummary } from "../types/evaluation";
import type { LLMCall, SpanNode, ToolCall, TraceDetail, TraceSummary } from "../types/trace";

const AGENT: AgentSummary = {
  id: "agent-1",
  project_id: "proj-1",
  name: "Support Bot",
  description: "Tier-1 agent",
  framework: "langgraph",
  is_active: true,
  created_at: "2026-12-21T09:00:00Z",
  updated_at: "2026-12-21T09:00:00Z",
};

const TRACE_SUMMARY: TraceSummary = {
  id: "trace-1",
  agent_id: "agent-1",
  project_id: "proj-1",
  external_trace_id: "ext-abc",
  status: "failed",
  error_message: "Tool timeout exceeded",
  start_time: "2026-12-21T10:00:00Z",
  end_time: "2026-12-21T10:00:02Z",
  total_latency_ms: 2000,
  created_at: "2026-12-21T10:00:02Z",
};

const TRACE_DETAIL: TraceDetail = {
  ...TRACE_SUMMARY,
  input_data: null,
  output_data: {},
  span_count: 2,
  evaluation_run_count: 1,
};

const NESTED_SPANS: SpanNode[] = [
  {
    id: "span-root",
    trace_id: "trace-1",
    parent_span_id: null,
    name: "agent_run",
    span_type: "agent",
    status: "completed",
    input_data: null,
    output_data: null,
    metadata: {},
    start_time: "2026-12-21T10:00:00Z",
    end_time: "2026-12-21T10:00:02Z",
    latency_ms: 2000,
    children: [
      {
        id: "span-child",
        trace_id: "trace-1",
        parent_span_id: "span-root",
        name: "search_kb",
        span_type: "tool",
        status: "failed",
        input_data: null,
        output_data: null,
        metadata: { error: "Connection reset" },
        start_time: "2026-12-21T10:00:00.500Z",
        end_time: "2026-12-21T10:00:01.500Z",
        latency_ms: 1000,
        children: [],
      },
      {
        id: "span-missing-dur",
        trace_id: "trace-1",
        parent_span_id: "span-root",
        name: "pending_step",
        span_type: "custom",
        status: "running",
        input_data: null,
        output_data: null,
        metadata: {},
        start_time: "2026-12-21T10:00:01.500Z",
        end_time: null,
        latency_ms: null,
        children: [],
      },
    ],
  },
];

const LLM_CALL_NULLABLE: LLMCall = {
  id: "llm-1",
  span_id: "span-root",
  provider: "openai",
  model_name: "gpt-4o-mini",
  input_tokens: 120,
  output_tokens: 45,
  total_tokens: 165,
  estimated_cost: null,
  latency_ms: null,
  request_metadata: {},
  response_metadata: {},
  created_at: "2026-12-21T10:00:01Z",
};

const TOOL_CALL: ToolCall = {
  id: "tool-1",
  span_id: "span-child",
  tool_name: "knowledge_search",
  arguments: { query: "refund policy" },
  result: null,
  status: "failed",
  error_message: "Upstream timeout",
  latency_ms: 420,
  created_at: "2026-12-21T10:00:01Z",
};

const EVAL_RUN: EvaluationRunSummary = {
  id: "eval-run-1",
  trace_id: "trace-1",
  definition_id: "def-1",
  evaluator_version: "1.0.0",
  status: "completed",
  overall_score: "0.85",
  error_message: null,
  idempotency_key: null,
  started_at: "2026-12-21T10:01:00Z",
  completed_at: "2026-12-21T10:01:01Z",
  created_at: "2026-12-21T10:01:00Z",
  result_count: 3,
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

describe("TraceExplorerPage", () => {
  it("renders traces, applies filters and sorting, and navigates on row click", async () => {
    const onNavigate = vi.fn();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/projects/proj-1/agents")) {
        return jsonResponse({ items: [AGENT], total: 1, limit: 100, offset: 0 });
      }
      if (url.includes("/api/v1/traces")) {
        return jsonResponse({ items: [TRACE_SUMMARY], total: 25, limit: 20, offset: 0 });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<TraceExplorerPage projectId="proj-1" onNavigate={onNavigate} />);

    await waitFor(() => {
      expect(screen.getByText("trace-1")).toBeInTheDocument();
    });
    const table = within(screen.getByRole("table", { name: /project traces/i }));
    expect(table.getByText("Support Bot")).toBeInTheDocument();
    expect(screen.getByText("ext: ext-abc")).toBeInTheDocument();
    expect(screen.getByText("Tool timeout exceeded")).toBeInTheDocument();
    expect(screen.getByText("2.00 s")).toBeInTheDocument();

    // Navigate to detail on row click
    fireEvent.click(screen.getByText("trace-1"));
    expect(onNavigate).toHaveBeenCalledWith("/projects/proj-1/traces/trace-1");

    // Apply status filter, sort by, and pagination
    fireEvent.change(screen.getByLabelText(/^status$/i), { target: { value: "failed" } });
    fireEvent.change(screen.getByLabelText(/sort by/i), { target: { value: "created_at" } });
    fireEvent.change(screen.getByLabelText(/order/i), { target: { value: "asc" } });

    await waitFor(() => {
      const urls = fetchMock.mock.calls.map((c) => String(c[0]));
      expect(
        urls.some(
          (u) =>
            u.includes("status=failed") &&
            u.includes("sort_by=created_at") &&
            u.includes("sort_order=asc"),
        ),
      ).toBe(true);
    });

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /^next$/i })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /^next$/i }));

    await waitFor(() => {
      const urls = fetchMock.mock.calls.map((c) => String(c[0]));
      expect(urls.some((u) => u.includes("offset=20"))).toBe(true);
    });
  });

  it("handles empty state and API failure retry", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (String(input).includes("/projects/proj-1/agents")) {
        return jsonResponse({ items: [], total: 0, limit: 100, offset: 0 });
      }
      return jsonResponse({ detail: "Server error" }, 500);
    });

    render(<TraceExplorerPage projectId="proj-1" onNavigate={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/unable to load traces/i);
    });

    fetchMock.mockResolvedValueOnce(jsonResponse({ items: [], total: 0, limit: 20, offset: 0 }));
    fireEvent.click(screen.getByRole("button", { name: /retry/i }));

    await waitFor(() => {
      expect(screen.getByText(/no traces found/i)).toBeInTheDocument();
    });
  });
});

describe("TraceDetailPage", () => {
  it("loads trace detail, nested spans with timeline, LLM calls, tool calls, raw I/O, and eval runs", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/traces/trace-1")) return jsonResponse(TRACE_DETAIL);
      if (url.endsWith("/agents/agent-1")) return jsonResponse(AGENT);
      if (url.endsWith("/traces/trace-1/spans")) {
        return jsonResponse({ trace_id: "trace-1", total: 3, items: NESTED_SPANS });
      }
      if (url.includes("/traces/trace-1/llm-calls")) {
        return jsonResponse({ items: [LLM_CALL_NULLABLE], total: 1, limit: 20, offset: 0 });
      }
      if (url.includes("/traces/trace-1/tool-calls")) {
        return jsonResponse({ items: [TOOL_CALL], total: 1, limit: 20, offset: 0 });
      }
      if (url.includes("/evaluations?trace_id=trace-1")) {
        return jsonResponse({ items: [EVAL_RUN], total: 1, limit: 20, offset: 0 });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <TraceDetailPage projectId="proj-1" traceId="trace-1" onNavigate={vi.fn()} />,
    );

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /trace detail/i })).toBeInTheDocument();
    });
    expect(screen.getByText(/agent: support bot/i)).toBeInTheDocument();
    expect(screen.getByText("eval-run-1")).toBeInTheDocument();
    expect(screen.getByText("0.85")).toBeInTheDocument();

    // Spans tab: nested children + timeline + collapse/expand
    fireEvent.click(screen.getByRole("tab", { name: /spans/i }));
    expect(screen.getByText("agent_run")).toBeInTheDocument();
    expect(screen.getByText("search_kb")).toBeInTheDocument();
    expect(screen.getByText("Connection reset")).toBeInTheDocument();
    expect(screen.getAllByTestId("span-timeline-fill").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByLabelText("pending_step timeline unavailable")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /collapse agent_run/i }));
    expect(screen.queryByText("search_kb")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /expand agent_run/i }));
    expect(screen.getByText("search_kb")).toBeInTheDocument();

    // LLM Calls tab: nullable cost & latency must render "—", never "$0.00"
    fireEvent.click(screen.getByRole("tab", { name: /llm calls/i }));
    await waitFor(() => {
      expect(screen.getByText("gpt-4o-mini")).toBeInTheDocument();
    });
    expect(screen.queryByText("$0.00")).not.toBeInTheDocument();
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(2);

    // Tool Calls tab: error + expandable JSON payload
    fireEvent.click(screen.getByRole("tab", { name: /tool calls/i }));
    await waitFor(() => {
      expect(screen.getByText("knowledge_search")).toBeInTheDocument();
    });
    expect(screen.getByText("Upstream timeout")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /inspect payload/i }));
    expect(screen.getByText(/"query": "refund policy"/)).toBeInTheDocument();
    expect(screen.getByText("Not captured")).toBeInTheDocument();

    // Raw I/O tab: distinguishes null vs empty object, collapsed by default
    fireEvent.click(screen.getByRole("tab", { name: /raw i\/o/i }));
    expect(screen.getByText(/not captured \(privacy default/i)).toBeInTheDocument();
    expect(screen.getByText(/captured as an empty object/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /expand payload/i })).toBeInTheDocument();
  });

  it("blocks display when trace belongs to a different project", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({ ...TRACE_DETAIL, project_id: "other-project" }),
    );

    render(
      <TraceDetailPage projectId="proj-1" traceId="trace-1" onNavigate={vi.fn()} />,
    );

    await waitFor(() => {
      expect(screen.getByText(/trace not found in this project/i)).toBeInTheDocument();
    });
  });
});
