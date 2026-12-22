import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EvaluationsPage } from "../pages/EvaluationsPage";
import type { AgentSummary } from "../types/agent";
import type {
  EvaluationDefinitionSummary,
  EvaluationResult,
  EvaluationRunDetail,
  EvaluationRunSummary,
  EvaluatorCatalogItem,
} from "../types/evaluation";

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

const CATALOG: EvaluatorCatalogItem[] = [
  {
    evaluator_type: "trace_execution_success",
    version: "1.0.0",
    category: "task_completion",
    allows_any_category: false,
    supported_categories: ["task_completion"],
    is_deterministic: true,
    is_optional: false,
    available: true,
    description: "Checks terminal trace status.",
    required_evidence: {},
    params_schema: { type: "object", properties: {} },
  },
  {
    evaluator_type: "required_phrases",
    version: "1.0.0",
    category: "response_correctness",
    allows_any_category: false,
    supported_categories: ["response_correctness"],
    is_deterministic: true,
    is_optional: false,
    available: true,
    description: "Checks required phrases in output.",
    required_evidence: { outputs: true },
    params_schema: { type: "object", required: ["phrases"], properties: { phrases: {} } },
  },
  {
    evaluator_type: "llm_judge",
    version: "1.0.0",
    category: "response_correctness",
    allows_any_category: true,
    supported_categories: ["response_correctness", "task_completion", "security"],
    is_deterministic: false,
    is_optional: true,
    available: false,
    description: "Optional consent-gated LLM judge.",
    required_evidence: {},
    params_schema: { type: "object", required: ["rubric"], properties: { rubric: {} } },
  },
];

const DEF_1: EvaluationDefinitionSummary = {
  id: "def-1",
  project_id: "proj-1",
  agent_id: null,
  name: "baseline-suite",
  version: "1.0.0",
  description: "Baseline deterministic checks",
  is_active: true,
  criterion_count: 2,
  created_at: "2026-12-21T09:00:00Z",
  updated_at: "2026-12-21T09:00:00Z",
};

const RUN_1: EvaluationRunSummary = {
  id: "run-1",
  trace_id: "trace-1",
  definition_id: "def-1",
  evaluator_version: "1.0.0",
  status: "completed",
  overall_score: null,
  error_message: null,
  idempotency_key: null,
  started_at: "2026-12-21T10:00:00Z",
  completed_at: "2026-12-21T10:00:01Z",
  created_at: "2026-12-21T10:00:00Z",
  result_count: 1,
};

const RESULT_1: EvaluationResult = {
  id: "res-1",
  evaluation_run_id: "run-1",
  metric_name: "exec_ok",
  status: "passed",
  category: "task_completion",
  score: "1.0000",
  passed: true,
  confidence: "1.0000",
  explanation: "Trace finished with status 'completed'.",
  metadata: { trace_status: "completed" },
  created_at: "2026-12-21T10:00:01Z",
};

const RUN_DETAIL: EvaluationRunDetail = {
  ...RUN_1,
  overall_score: "1.0000",
  definition_snapshot: { name: "baseline-suite", version: "1.0.0" },
  category_scores: { task_completion: { score: "1.0000" } },
  results: [RESULT_1],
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

describe("EvaluationsPage", () => {
  it("loads catalog, runs, definitions, validates params on create, and toggles definition status", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.endsWith("/api/v1/evaluators")) {
        return jsonResponse({ total: CATALOG.length, items: CATALOG });
      }
      if (url.includes("/projects/proj-1/agents")) {
        return jsonResponse({ items: [AGENT], total: 1, limit: 100, offset: 0 });
      }
      if (url.includes("/projects/proj-1/evaluation-definitions") && method === "GET") {
        return jsonResponse({ items: [DEF_1], total: 1, limit: 20, offset: 0 });
      }
      if (url.endsWith("/projects/proj-1/evaluation-definitions") && method === "POST") {
        return jsonResponse({ ...DEF_1, id: "def-2", name: "phrases-suite" }, 201);
      }
      if (url.endsWith("/evaluation-definitions/def-1/status") && method === "PATCH") {
        return jsonResponse({ ...DEF_1, is_active: false });
      }
      if (url.includes("/api/v1/evaluations?")) {
        return jsonResponse({ items: [RUN_1], total: 1, limit: 20, offset: 0 });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<EvaluationsPage projectId="proj-1" role="admin" />);

    await waitFor(() => {
      expect(screen.getByText("run-1")).toBeInTheDocument();
    });
    // Nullable overall_score renders "—"
    expect(screen.getByText("—")).toBeInTheDocument();

    // Switch to Definitions tab & deactivate
    fireEvent.click(screen.getByRole("tab", { name: /definitions/i }));
    await waitFor(() => {
      expect(screen.getByText("baseline-suite")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: /deactivate/i }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/evaluation-definitions/def-1/status",
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ is_active: false }),
        }),
      );
    });

    // Open New definition modal -> validate required param missing -> fix & submit
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /new definition/i })).not.toBeDisabled();
    });
    fireEvent.click(screen.getByRole("button", { name: /new definition/i }));
    const dialog = within(screen.getByRole("dialog"));
    fireEvent.change(dialog.getByLabelText(/definition name/i), {
      target: { value: "phrases-suite" },
    });
    fireEvent.change(dialog.getByLabelText(/^evaluator$/i), {
      target: { value: "required_phrases" },
    });
    expect(dialog.getByText(/required: phrases/i)).toBeInTheDocument();

    fireEvent.click(dialog.getByRole("button", { name: /create definition/i }));
    await waitFor(() => {
      expect(dialog.getByRole("alert")).toHaveTextContent(/missing required parameter\(s\): phrases/i);
    });

    fireEvent.change(dialog.getByLabelText(/parameters \(json object\)/i), {
      target: { value: '{"phrases":["thank you"]}' },
    });
    fireEvent.click(dialog.getByRole("button", { name: /create definition/i }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/projects/proj-1/evaluation-definitions",
        expect.objectContaining({ method: "POST" }),
      );
    });
  });

  it("opens run detail modal with category scores, results, and triggers evaluation", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.endsWith("/api/v1/evaluators")) {
        return jsonResponse({ total: CATALOG.length, items: CATALOG });
      }
      if (url.includes("/projects/proj-1/agents")) {
        return jsonResponse({ items: [AGENT], total: 1, limit: 100, offset: 0 });
      }
      if (url.includes("/projects/proj-1/evaluation-definitions")) {
        return jsonResponse({ items: [DEF_1], total: 1, limit: 100, offset: 0 });
      }
      if (url.endsWith("/api/v1/evaluations") && method === "POST") {
        return jsonResponse(RUN_DETAIL, 201);
      }
      if (url.endsWith("/api/v1/evaluations/run-1")) {
        return jsonResponse(RUN_DETAIL);
      }
      if (url.includes("/api/v1/evaluations/run-1/results")) {
        return jsonResponse({ items: [RESULT_1], total: 1, limit: 20, offset: 0 });
      }
      if (url.includes("/api/v1/evaluations?")) {
        return jsonResponse({ items: [RUN_1], total: 1, limit: 20, offset: 0 });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<EvaluationsPage projectId="proj-1" role="member" />);

    await waitFor(() => {
      expect(screen.getByText("run-1")).toBeInTheDocument();
    });

    // Member cannot create definitions
    expect(screen.queryByRole("button", { name: /new definition/i })).not.toBeInTheDocument();

    // Run evaluation trigger
    fireEvent.click(screen.getByRole("button", { name: /run evaluation/i }));
    const runDialog = within(screen.getByRole("dialog"));
    fireEvent.change(runDialog.getByLabelText(/trace id/i), { target: { value: "trace-1" } });
    await waitFor(() => {
      expect(runDialog.getByRole("button", { name: /^run evaluation$/i })).not.toBeDisabled();
    });
    fireEvent.click(runDialog.getByRole("button", { name: /^run evaluation$/i }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/evaluations",
        expect.objectContaining({ method: "POST" }),
      );
    });

    // Detail modal opens automatically on completion
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /evaluation run details/i })).toBeInTheDocument();
      expect(screen.getByText("exec_ok")).toBeInTheDocument();
    });
    expect(screen.getByText(/trace finished with status 'completed'/i)).toBeInTheDocument();
    expect(screen.getByText("Category Scores")).toBeInTheDocument();
  });
});
