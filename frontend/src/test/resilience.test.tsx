import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ErrorBoundary } from "../components/ui/ErrorBoundary";
import { OverviewPage } from "../pages/OverviewPage";
import { isAbortError } from "../services/api";
import type { Project } from "../types/project";

const PROJECT: Project = {
  id: "proj-resilience",
  name: "Resilience Workspace",
  description: "Testing cancellation and boundary recovery",
  current_user_role: "viewer",
  created_at: "2026-12-21T09:00:00Z",
  updated_at: "2026-12-21T09:00:00Z",
};

function summaryPayload(totalTraces: number) {
  return {
    project_id: PROJECT.id,
    agent_id: null,
    start_from: null,
    start_to: null,
    traces: {
      total: totalTraces,
      completed: totalTraces,
      failed: 0,
      running: 0,
      terminal_count: totalTraces,
      success_rate: totalTraces > 0 ? "1.0000" : null,
    },
    latency_ms: { sample_count: 0, avg: null, p50: null, p95: null },
    tokens: { llm_call_count: 0, input_tokens: 0, output_tokens: 0, total_tokens: 0 },
    cost: { total_estimated_cost: null, priced_call_count: 0, total_call_count: 0 },
    tool_calls: { total: 0, completed: 0, failed: 0, running: 0, terminal_count: 0, failure_rate: null },
    evaluations: { run_count: 0, scored_run_count: 0, avg_overall_score: null },
  };
}

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("ErrorBoundary", () => {
  it("catches render errors without exposing internal details and recovers on retry", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    let shouldThrow = true;

    function FlakyChild() {
      if (shouldThrow) {
        throw new Error("SECRET_INTERNAL_STACK_DETAIL");
      }
      return <p>Recovered content</p>;
    }

    render(
      <ErrorBoundary>
        <FlakyChild />
      </ErrorBoundary>,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(/unable to render this view/i);
    expect(screen.queryByText(/SECRET_INTERNAL_STACK_DETAIL/)).not.toBeInTheDocument();

    shouldThrow = false;
    fireEvent.click(screen.getByRole("button", { name: /try again/i }));
    expect(screen.getByText("Recovered content")).toBeInTheDocument();

    consoleError.mockRestore();
  });
});

describe("Request cancellation and stale-response protection", () => {
  it("identifies AbortError safely", () => {
    const abortErr = new DOMException("Aborted", "AbortError");
    expect(isAbortError(abortErr)).toBe(true);
    expect(isAbortError(new Error("Network error"))).toBe(false);
    expect(isAbortError(null)).toBe(false);
  });

  it("aborts obsolete overview requests on filter change and ignores AbortError", async () => {
    const capturedSignals: AbortSignal[] = [];
    let callCount = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/analytics/summary")) {
        const signal = init?.signal as AbortSignal | undefined;
        if (signal) capturedSignals.push(signal);
        callCount += 1;
        if (callCount === 1) {
          return new Promise<Response>((_resolve, reject) => {
            signal?.addEventListener("abort", () => {
              reject(new DOMException("Aborted", "AbortError"));
            });
          });
        }
        return jsonResponse(summaryPayload(42));
      }
      if (url.includes("/analytics/trends")) {
        return jsonResponse({
          project_id: PROJECT.id,
          agent_id: null,
          bucket: "day",
          start_from: null,
          start_to: null,
          items: [],
        });
      }
      if (url.includes("/agents/metrics")) {
        return jsonResponse({
          project_id: PROJECT.id,
          start_from: null,
          start_to: null,
          items: [],
        });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <OverviewPage
        project={PROJECT}
        role="viewer"
        onNavigate={vi.fn()}
        onCreateProject={vi.fn()}
      />,
    );

    // Wait for first request signal to be captured, then immediately change filter
    await waitFor(() => {
      expect(capturedSignals.length).toBeGreaterThanOrEqual(1);
    });
    const firstSignal = capturedSignals[0];

    fireEvent.click(screen.getByRole("button", { name: /24 hours/i }));

    await waitFor(() => {
      expect(firstSignal.aborted).toBe(true);
      expect(screen.getByText("42")).toBeInTheDocument();
    });

    // Cancellation must never surface as an error banner
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
