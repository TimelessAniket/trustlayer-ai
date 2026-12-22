import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import App from "../App";
import { sanitizeRedirectPath } from "../lib/router";
import { apiRequest, getAccessToken, setAccessToken } from "../services/api";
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

const VIEWER_PROJECT: Project = {
  id: "22222222-2222-2222-2222-222222222222",
  name: "Read Only Workspace",
  description: "Viewer scope project",
  current_user_role: "viewer",
  created_at: "2026-12-21T09:00:00Z",
  updated_at: "2026-12-21T09:00:00Z",
};

const OWNER_PROJECT: Project = {
  id: "33333333-3333-3333-3333-333333333333",
  name: "Owner Workspace",
  description: "Full access project",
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

describe("Router redirect sanitization", () => {
  it("preserves safe relative paths and blocks open redirects or auth loops", () => {
    expect(sanitizeRedirectPath("/projects/abc")).toBe("/projects/abc");
    expect(sanitizeRedirectPath("//evil.example")).toBe("/");
    expect(sanitizeRedirectPath("https://evil.example")).toBe("/");
    expect(sanitizeRedirectPath("/login")).toBe("/");
    expect(sanitizeRedirectPath("/register?foo=1")).toBe("/");
    expect(sanitizeRedirectPath(null)).toBe("/");
  });
});

describe("API client single-flight refresh & storage security", () => {
  it("coordinates simultaneous 401 responses into a single refresh call", async () => {
    setCsrfCookie("csrf-nonce.sig");
    setAccessToken("expired-jwt");

    let refreshCalls = 0;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        refreshCalls += 1;
        await new Promise((r) => setTimeout(r, 20));
        return jsonResponse({
          access_token: "fresh-jwt",
          token_type: "bearer",
          expires_in: 900,
        });
      }
      const headers = (init?.headers ?? {}) as Record<string, string>;
      if (headers.Authorization === "Bearer fresh-jwt") {
        return jsonResponse({ ok: true });
      }
      return jsonResponse({ detail: "Expired" }, 401);
    });

    const [a, b, c] = await Promise.all([
      apiRequest<{ ok: boolean }>("/projects"),
      apiRequest<{ ok: boolean }>("/projects"),
      apiRequest<{ ok: boolean }>("/projects"),
    ]);

    expect(a.ok && b.ok && c.ok).toBe(true);
    expect(refreshCalls).toBe(1);
    expect(getAccessToken()).toBe("fresh-jwt");
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    fetchMock.mockRestore();
  });

  it("clears in-memory access token when refresh fails", async () => {
    setCsrfCookie("csrf-nonce.sig");
    setAccessToken("stale-jwt");

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (String(input).endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ detail: "Invalid refresh token." }, 401);
      }
      return jsonResponse({ detail: "Authentication required." }, 401);
    });

    await expect(apiRequest("/auth/me")).rejects.toThrow();
    expect(getAccessToken()).toBeNull();
    fetchMock.mockRestore();
  });
});

describe("Auth pages, protected routes, and role-aware dashboard", () => {
  it("redirects unauthenticated users to login preserving intended destination", async () => {
    window.history.replaceState({}, "", "/workspace/reports");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse({ detail: "unauth" }, 401));

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /sign in to your workspace/i })).toBeInTheDocument();
      expect(window.location.pathname).toBe("/login");
    });
    expect(window.location.search).toContain("next=%2Fworkspace%2Freports");
  });

  it("supports login success, login failure, and never stores tokens in web storage", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/login")) {
        return jsonResponse({ detail: "Invalid email or password." }, 401);
      }
      return jsonResponse({ detail: "unauth" }, 401);
    });

    render(<App />);
    await waitFor(() => screen.getByLabelText(/email address/i));

    fireEvent.change(screen.getByLabelText(/email address/i), {
      target: { value: "alice@example.com" },
    });
    fireEvent.change(screen.getByLabelText(/^password$/i), {
      target: { value: "wrong-password" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/invalid email or password/i);
    });

    fetchMock.mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/login")) {
        return jsonResponse({
          access_token: "mem-only-jwt",
          token_type: "bearer",
          expires_in: 900,
          user: SAMPLE_USER,
        });
      }
      if (url.includes("/analytics/summary")) {
        return jsonResponse({
          project_id: VIEWER_PROJECT.id,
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
        return jsonResponse({ project_id: VIEWER_PROJECT.id, agent_id: null, bucket: "day", start_from: null, start_to: null, items: [] });
      }
      if (url.includes("/agents/metrics")) {
        return jsonResponse({ project_id: VIEWER_PROJECT.id, start_from: null, start_to: null, items: [] });
      }
      if (url.includes("/api/v1/projects?")) {
        return jsonResponse({ items: [], total: 0, limit: 50, offset: 0 });
      }
      return jsonResponse({ detail: "not found" }, 404);
    });

    fireEvent.change(screen.getByLabelText(/^password$/i), {
      target: { value: "CorrectHorseBatteryStaple!99" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^sign in$/i }));

    await waitFor(() => {
      expect(screen.getByText(/no accessible projects yet/i)).toBeInTheDocument();
    });
    expect(getAccessToken()).toBe("mem-only-jwt");
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });

  it("validates registration client-side and handles successful registration", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (String(input).endsWith("/api/v1/auth/register")) {
        return jsonResponse(SAMPLE_USER, 201);
      }
      return jsonResponse({ detail: "unauth" }, 401);
    });

    window.history.replaceState({}, "", "/register");
    render(<App />);
    await waitFor(() => screen.getByRole("heading", { name: /create your account/i }));

    fireEvent.change(screen.getByLabelText(/email address/i), {
      target: { value: "alice@example.com" },
    });
    fireEvent.change(screen.getByLabelText(/^password$/i), {
      target: { value: "short" },
    });
    fireEvent.change(screen.getByLabelText(/confirm password/i), {
      target: { value: "short" },
    });
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/between 12 and 128/i);
    });

    fireEvent.change(screen.getByLabelText(/^password$/i), {
      target: { value: "CorrectHorseBatteryStaple!99" },
    });
    fireEvent.change(screen.getByLabelText(/confirm password/i), {
      target: { value: "CorrectHorseBatteryStaple!99" },
    });
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));

    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent(/account created/i);
    });
  });

  it("restores session, switches projects, shows role-aware UI, and logs out cleanly", async () => {
    setCsrfCookie("valid-nonce.sig");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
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
          project_id: VIEWER_PROJECT.id,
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
        return jsonResponse({ project_id: VIEWER_PROJECT.id, agent_id: null, bucket: "day", start_from: null, start_to: null, items: [] });
      }
      if (url.includes("/agents/metrics")) {
        return jsonResponse({ project_id: VIEWER_PROJECT.id, start_from: null, start_to: null, items: [] });
      }
      if (url.includes("/api/v1/projects?")) {
        return jsonResponse({
          items: [VIEWER_PROJECT, OWNER_PROJECT],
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

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /read only workspace/i })).toBeInTheDocument();
    });

    // Viewer project hides member/admin/owner sections.
    expect(screen.getByText(/^observability$/i)).toBeInTheDocument();
    expect(screen.queryByText(/owner controls/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/admin controls/i)).not.toBeInTheDocument();

    // Switching to owner project displays owner/admin/member sections.
    fireEvent.change(screen.getByLabelText(/active project/i), {
      target: { value: OWNER_PROJECT.id },
    });
    await waitFor(() => {
      expect(screen.getByText(/owner controls/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/admin controls/i)).toBeInTheDocument();
    expect(screen.getByText(/member actions/i)).toBeInTheDocument();

    // Logout clears token and returns user to login page.
    fireEvent.click(screen.getByRole("button", { name: /^sign out$/i }));
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /sign in to your workspace/i })).toBeInTheDocument();
    });
    expect(getAccessToken()).toBeNull();
  });

  it("provides visible focus-visible styles, 44px touch targets, and working login/register navigation", async () => {
    window.history.replaceState({}, "", "/login");
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse({ detail: "unauth" }, 401));

    render(<App />);

    const toRegister = await screen.findByRole("button", { name: /create an account/i });
    const showPassword = screen.getByRole("button", { name: /show password/i });
    const submitLogin = screen.getByRole("button", { name: /^sign in$/i });

    expect(toRegister.className).toContain("min-h-[44px]");
    expect(toRegister.className).toContain("focus-visible:outline-sky-400");
    expect(showPassword.className).toContain("focus-visible:outline-sky-400");
    expect(submitLogin.className).toContain("focus-visible:outline-sky-400");

    fireEvent.click(toRegister);
    const toLogin = await screen.findByRole("button", { name: /^sign in$/i });
    expect(screen.getByRole("heading", { name: /create your account/i })).toBeInTheDocument();
    expect(toLogin.className).toContain("min-h-[44px]");
    expect(toLogin.className).toContain("focus-visible:outline-sky-400");
    expect(screen.getByRole("button", { name: /create account/i }).className).toContain(
      "focus-visible:outline-sky-400",
    );

    fireEvent.click(toLogin);
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /sign in to your workspace/i })).toBeInTheDocument();
    });
  });
});
