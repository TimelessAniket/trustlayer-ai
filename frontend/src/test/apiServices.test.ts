import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, setAccessToken } from "../services/api";
import { agentService } from "../services/agentService";
import { apiKeyService } from "../services/apiKeyService";
import { evaluationService } from "../services/evaluationService";
import { memberService } from "../services/memberService";
import { projectService } from "../services/projectService";
import { traceService } from "../services/traceService";

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  setAccessToken(null);
});

describe("Typed API services request construction and error handling", () => {
  it("constructs projectService requests accurately", async () => {
    setAccessToken("jwt-1");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({ items: [], total: 0, limit: 20, offset: 5 }),
    );

    await projectService.listProjects(20, 5);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/projects?limit=20&offset=5",
      expect.objectContaining({ method: "GET" }),
    );

    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
    await projectService.deleteProject("proj-1");
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/v1/projects/proj-1",
      expect.objectContaining({ method: "DELETE" }),
    );
  });

  it("constructs agentService requests with filters", async () => {
    setAccessToken("jwt-1");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({ items: [], total: 0, limit: 10, offset: 0 }),
    );

    await agentService.listAgents("proj-1", {
      framework: "langgraph",
      is_active: true,
      search: "support",
      limit: 10,
      offset: 0,
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/projects/proj-1/agents?framework=langgraph&is_active=true&search=support&limit=10&offset=0",
      expect.objectContaining({ method: "GET" }),
    );

    fetchMock.mockResolvedValueOnce(jsonResponse({ id: "agent-1" }));
    await agentService.updateAgentStatus("agent-1", { is_active: false });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/v1/agents/agent-1/status",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({ is_active: false }),
      }),
    );
  });

  it("constructs traceService requests for list and subresources", async () => {
    setAccessToken("jwt-1");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({ items: [], total: 0, limit: 25, offset: 0 }),
    );

    await traceService.listTraces({
      project_id: "proj-1",
      status: "failed",
      sort_by: "start_time",
      sort_order: "desc",
      limit: 25,
      offset: 0,
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/traces?project_id=proj-1&status=failed&sort_by=start_time&sort_order=desc&limit=25&offset=0",
      expect.objectContaining({ method: "GET" }),
    );

    fetchMock.mockResolvedValueOnce(jsonResponse({ trace_id: "t-1", total: 0, items: [] }));
    await traceService.getTraceSpans("t-1");
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/v1/traces/t-1/spans",
      expect.objectContaining({ method: "GET" }),
    );
  });

  it("constructs evaluationService requests for definitions, runs, and results", async () => {
    setAccessToken("jwt-1");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({ items: [], total: 0, limit: 20, offset: 0 }),
    );

    await evaluationService.listDefinitions("proj-1", { is_active: true, limit: 20 });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/projects/proj-1/evaluation-definitions?is_active=true&limit=20",
      expect.objectContaining({ method: "GET" }),
    );

    fetchMock.mockResolvedValueOnce(jsonResponse({ items: [], total: 0, limit: 10, offset: 0 }));
    await evaluationService.listRunResults("run-1", { status: "passed", limit: 10 });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/v1/evaluations/run-1/results?status=passed&limit=10",
      expect.objectContaining({ method: "GET" }),
    );
  });

  it("constructs memberService and apiKeyService requests and propagates ApiError", async () => {
    setAccessToken("jwt-1");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({ items: [], total: 0, limit: 10, offset: 0 }),
    );

    await memberService.listMembers("proj-1", { limit: 10, offset: 0 });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/projects/proj-1/members?limit=10&offset=0",
      expect.objectContaining({ method: "GET" }),
    );

    await apiKeyService.listKeys("proj-1", "agent-1", { limit: 10, offset: 0 });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/v1/projects/proj-1/agents/agent-1/api-keys?limit=10&offset=0",
      expect.objectContaining({ method: "GET" }),
    );

    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: "Forbidden" }, 403));
    await expect(apiKeyService.revokeKey("proj-1", "agent-1", "key-1")).rejects.toMatchObject({
      name: "ApiError",
      status: 403,
      code: "forbidden",
    } satisfies Partial<ApiError>);
  });
});
