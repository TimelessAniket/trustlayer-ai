import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import App from "../App";
import { parseRoute, projectSectionPath, traceDetailPath } from "../lib/router";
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

const PROJECT_A: Project = {
  id: "22222222-2222-2222-2222-222222222222",
  name: "Alpha Agents",
  description: "Primary workspace",
  current_user_role: "viewer",
  created_at: "2026-12-21T09:00:00Z",
  updated_at: "2026-12-21T09:00:00Z",
};

const PROJECT_B: Project = {
  id: "33333333-3333-3333-3333-333333333333",
  name: "Beta Agents",
  description: "Secondary workspace",
  current_user_role: "owner",
  created_at: "2026-12-21T09:30:00Z",
  updated_at: "2026-12-21T09:30:00Z",
};

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function setCsrfCookie(value = "nonce.signature"): void {
  document.cookie = `trustlayer_csrf_token=${value}; Path=/`;
}

function mockAuthenticatedFetch() {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = String(input);
    if (url.endsWith("/api/v1/auth/refresh")) {
      return jsonResponse({
        access_token: "restored-jwt",
        token_type: "bearer",
        expires_in: 900,
      });
    }
    if (url.endsWith("/api/v1/auth/me")) {
      return jsonResponse(SAMPLE_USER);
    }
    if (url.includes("/analytics/summary")) {
      return jsonResponse({
        project_id: PROJECT_A.id,
        agent_id: null,
        start_from: null,
        start_to: null,
        traces: { total: 0, completed: 0, failed: 0, running: 0, terminal_count: 0, success_rate: null },
        latency_ms: { sample_count: 0, avg: null, p50: null, p95: null },
        tokens: { llm_call_count: 0, input_tokens: 0, output_tokens: 0, total_tokens: 0 },
        cost: { total_estimated_cost: null, priced_call_count: 0, total_call_count: 0 },
        tool_calls: { total: 0, completed: 0, failed: 0, running: 0, terminal_count: 0, failure_rate: null },
        evaluations: { run_count: 0, scored_run_count: 0, avg_overall_score: null },
      });
    }
    if (url.includes("/analytics/trends")) {
      return jsonResponse({ project_id: PROJECT_A.id, agent_id: null, bucket: "day", start_from: null, start_to: null, items: [] });
    }
    if (url.includes("/agents/metrics")) {
      return jsonResponse({ project_id: PROJECT_A.id, start_from: null, start_to: null, items: [] });
    }
    if (url.includes("/api/v1/projects?")) {
      return jsonResponse({
        items: [PROJECT_A, PROJECT_B],
        total: 2,
        limit: 50,
        offset: 0,
      });
    }
    if (url.endsWith("/api/v1/auth/logout")) {
      return jsonResponse({ revoked: true });
    }
    return jsonResponse({ detail: "not found" }, 404);
  });
}

describe("Project-scoped route parsing", () => {
  it("parses all supported project-scoped routes and falls back on unknown paths", () => {
    expect(parseRoute("/")).toEqual({ kind: "root" });
    expect(parseRoute("/login")).toEqual({ kind: "login" });
    expect(parseRoute("/register")).toEqual({ kind: "register" });
    expect(parseRoute(`/projects/${PROJECT_A.id}/overview`)).toEqual({
      kind: "project",
      projectId: PROJECT_A.id,
      section: "overview",
    });
    expect(parseRoute(`/projects/${PROJECT_A.id}/traces`)).toEqual({
      kind: "project",
      projectId: PROJECT_A.id,
      section: "traces",
    });
    expect(parseRoute(`/projects/${PROJECT_A.id}/traces/trace-123`)).toEqual({
      kind: "trace-detail",
      projectId: PROJECT_A.id,
      traceId: "trace-123",
    });
    expect(parseRoute(`/projects/${PROJECT_A.id}/evaluations`)).toEqual({
      kind: "project",
      projectId: PROJECT_A.id,
      section: "evaluations",
    });
    expect(parseRoute(`/projects/${PROJECT_A.id}/agents`)).toEqual({
      kind: "project",
      projectId: PROJECT_A.id,
      section: "agents",
    });
    expect(parseRoute(`/projects/${PROJECT_A.id}/settings`)).toEqual({
      kind: "project",
      projectId: PROJECT_A.id,
      section: "settings",
    });
    expect(parseRoute("/unknown/path")).toEqual({
      kind: "not-found",
      pathname: "/unknown/path",
    });
    expect(projectSectionPath(PROJECT_A.id, "traces")).toBe(`/projects/${PROJECT_A.id}/traces`);
    expect(traceDetailPath(PROJECT_A.id, "t/1")).toBe(`/projects/${PROJECT_A.id}/traces/t%2F1`);
  });
});

describe("AppShell, sidebar navigation, project switching, and route placeholders", () => {
  it("redirects authenticated root to first project overview and navigates via sidebar", async () => {
    setCsrfCookie("valid-nonce.sig");
    window.history.replaceState({}, "", "/");
    mockAuthenticatedFetch();

    render(<App />);

    await waitFor(() => {
      expect(window.location.pathname).toBe(`/projects/${PROJECT_A.id}/overview`);
    });

    expect(screen.getByText(/total traces/i)).toBeInTheDocument();

    const nav = screen.getByRole("navigation", { name: /project navigation/i });
    expect(nav).toBeInTheDocument();

    // Navigate to Traces (now implemented)
    fireEvent.click(screen.getByRole("link", { name: /^traces$/i }));
    await waitFor(() => {
      expect(window.location.pathname).toBe(`/projects/${PROJECT_A.id}/traces`);
    });
    expect(screen.getByRole("heading", { name: /^traces$/i })).toBeInTheDocument();

    // Switch project while on Traces -> stays on Traces for Project B
    fireEvent.change(screen.getByLabelText(/active project/i), {
      target: { value: PROJECT_B.id },
    });
    await waitFor(() => {
      expect(window.location.pathname).toBe(`/projects/${PROJECT_B.id}/traces`);
    });

    // Evaluations is now implemented
    fireEvent.click(screen.getByRole("link", { name: /^evaluations$/i }));
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /^evaluations$/i })).toBeInTheDocument();
    });

    // Agents and Project Settings are now implemented pages
    fireEvent.click(screen.getByRole("link", { name: /^agents$/i }));
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /^agents$/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("link", { name: /^project settings$/i }));
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /^project settings$/i })).toBeInTheDocument();
    });
  });

  it("renders trace detail error/empty state for direct project trace URL", async () => {
    setCsrfCookie("valid-nonce.sig");
    window.history.replaceState({}, "", `/projects/${PROJECT_B.id}/traces/trace-abc`);
    mockAuthenticatedFetch();

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/unable to load trace/i);
    });
  });

  it("shows missing project empty state when navigating to inaccessible project URL", async () => {
    setCsrfCookie("valid-nonce.sig");
    window.history.replaceState({}, "", "/projects/99999999-9999-9999-9999-999999999999/overview");
    mockAuthenticatedFetch();

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText(/project not found/i)).toBeInTheDocument();
    });
  });
});
