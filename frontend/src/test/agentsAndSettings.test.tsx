import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AgentsPage } from "../pages/AgentsPage";
import { ProjectSettingsPage } from "../pages/ProjectSettingsPage";
import type { Agent, AgentSummary } from "../types/agent";
import type { AgentAPIKey, AgentAPIKeyCreateResponse } from "../types/apiKey";
import type { ProjectMember } from "../types/member";
import type { Project } from "../types/project";

const PROJECT: Project = {
  id: "proj-1",
  name: "Support Workspace",
  description: "Initial description",
  current_user_role: "owner",
  created_at: "2026-12-21T09:00:00Z",
  updated_at: "2026-12-21T09:00:00Z",
};

const AGENT_SUMMARY: AgentSummary = {
  id: "agent-1",
  project_id: "proj-1",
  name: "Billing Bot",
  description: "Handles billing questions",
  framework: "langgraph",
  is_active: true,
  created_at: "2026-12-21T09:00:00Z",
  updated_at: "2026-12-21T09:00:00Z",
};

const AGENT_DETAIL: Agent = {
  ...AGENT_SUMMARY,
  configuration: { temperature: 0.2 },
};

const MEMBER_1: ProjectMember = {
  id: "mem-1",
  project_id: "proj-1",
  user_id: "user-1",
  email: "owner@example.com",
  full_name: "Owner User",
  role: "owner",
  invited_by_user_id: null,
  created_at: "2026-12-21T09:00:00Z",
  updated_at: "2026-12-21T09:00:00Z",
};

const KEY_1: AgentAPIKey = {
  id: "key-1",
  project_id: "proj-1",
  agent_id: "agent-1",
  name: "runner-key",
  key_prefix: "tl_dev_abc123",
  pepper_version: 1,
  created_by_user_id: "user-1",
  expires_at: null,
  revoked_at: null,
  revoked_by_user_id: null,
  last_used_at: "2026-12-21T10:00:00Z",
  created_at: "2026-12-21T09:00:00Z",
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

describe("AgentsPage", () => {
  it("lists agents, applies search/framework/status filters, and handles viewer read-only RBAC", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({ items: [AGENT_SUMMARY], total: 1, limit: 20, offset: 0 }),
    );

    render(<AgentsPage projectId="proj-1" role="viewer" />);

    await waitFor(() => {
      expect(screen.getByText("Billing Bot")).toBeInTheDocument();
    });

    // Viewer cannot register, edit, deactivate, or delete agents
    expect(screen.queryByRole("button", { name: /register agent/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^edit$/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /deactivate/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^delete$/i })).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/^search$/i), { target: { value: "Billing" } });
    fireEvent.change(screen.getByLabelText(/^framework$/i), { target: { value: "langgraph" } });
    fireEvent.change(screen.getByLabelText(/^status$/i), { target: { value: "active" } });
    fireEvent.click(screen.getByRole("button", { name: /^filter$/i }));

    await waitFor(() => {
      const urls = fetchMock.mock.calls.map((c) => String(c[0]));
      expect(
        urls.some(
          (u) =>
            u.includes("search=Billing") &&
            u.includes("framework=langgraph") &&
            u.includes("is_active=true"),
        ),
      ).toBe(true);
    });
  });

  it("supports creating, editing, toggling status, and deleting agents for owner", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.includes("/projects/proj-1/agents") && method === "GET") {
        return jsonResponse({ items: [AGENT_SUMMARY], total: 1, limit: 20, offset: 0 });
      }
      if (url.endsWith("/projects/proj-1/agents") && method === "POST") {
        return jsonResponse({ ...AGENT_DETAIL, id: "agent-2", name: "New Agent" }, 201);
      }
      if (url.endsWith("/agents/agent-1") && method === "GET") {
        return jsonResponse(AGENT_DETAIL);
      }
      if (url.endsWith("/agents/agent-1") && method === "PATCH") {
        return jsonResponse({ ...AGENT_DETAIL, name: "Billing Bot v2" });
      }
      if (url.endsWith("/agents/agent-1/status") && method === "PATCH") {
        return jsonResponse({ ...AGENT_DETAIL, is_active: false });
      }
      if (url.endsWith("/agents/agent-1") && method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(<AgentsPage projectId="proj-1" role="owner" />);
    await waitFor(() => screen.getByText("Billing Bot"));

    // Create agent with invalid JSON first, then valid
    fireEvent.click(screen.getByRole("button", { name: /register agent/i }));
    const createDialog = within(screen.getByRole("dialog"));
    fireEvent.change(createDialog.getByLabelText(/agent name/i), {
      target: { value: "New Agent" },
    });
    fireEvent.change(createDialog.getByLabelText(/configuration/i), {
      target: { value: "not-json" },
    });
    fireEvent.click(createDialog.getByRole("button", { name: /^register agent$/i }));
    await waitFor(() => {
      expect(createDialog.getByRole("alert")).toHaveTextContent(/valid json/i);
    });

    fireEvent.change(createDialog.getByLabelText(/configuration/i), {
      target: { value: "{}" },
    });
    fireEvent.click(createDialog.getByRole("button", { name: /^register agent$/i }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/projects/proj-1/agents",
        expect.objectContaining({ method: "POST" }),
      );
    });

    // Edit agent
    fireEvent.click(screen.getByRole("button", { name: /^edit$/i }));
    await waitFor(() => screen.getByRole("dialog"));
    fireEvent.change(screen.getByLabelText(/agent name/i), { target: { value: "Billing Bot v2" } });
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/agents/agent-1",
        expect.objectContaining({ method: "PATCH" }),
      );
    });

    // Deactivate
    fireEvent.click(screen.getByRole("button", { name: /deactivate/i }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/agents/agent-1/status",
        expect.objectContaining({
          method: "PATCH",
          body: JSON.stringify({ is_active: false }),
        }),
      );
    });

    // Delete
    fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));
    await waitFor(() => screen.getByRole("dialog"));
    fireEvent.click(screen.getByRole("button", { name: /delete agent/i }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/agents/agent-1",
        expect.objectContaining({ method: "DELETE" }),
      );
    });
  });

  it("renders error banner and retries when agent fetch fails", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(jsonResponse({ detail: "Boom" }, 500))
      .mockResolvedValueOnce(jsonResponse({ items: [], total: 0, limit: 20, offset: 0 }));

    render(<AgentsPage projectId="proj-1" role="member" />);
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/unable to load agents/i);
    });

    fireEvent.click(screen.getByRole("button", { name: /retry/i }));
    await waitFor(() => {
      expect(screen.getByText(/no agents found/i)).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});

describe("ProjectSettingsPage", () => {
  it("updates general settings while preserving role", async () => {
    const onProjectUpdated = vi.fn();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({
        ...PROJECT,
        name: "Renamed Workspace",
        current_user_role: null,
      }),
    );

    render(
      <ProjectSettingsPage
        project={PROJECT}
        role="owner"
        onProjectUpdated={onProjectUpdated}
        onProjectDeleted={vi.fn()}
      />,
    );

    fireEvent.change(screen.getByLabelText(/project name/i), {
      target: { value: "Renamed Workspace" },
    });
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));

    await waitFor(() => {
      expect(onProjectUpdated).toHaveBeenCalledWith(
        expect.objectContaining({
          name: "Renamed Workspace",
          current_user_role: "owner",
        }),
      );
    });
    expect(screen.getByRole("status")).toHaveTextContent(/saved/i);
  });

  it("manages members and surfaces backend last-owner conflict gracefully", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.includes("/projects/proj-1/members") && method === "GET") {
        return jsonResponse({ items: [MEMBER_1], total: 1, limit: 20, offset: 0 });
      }
      if (url.endsWith("/projects/proj-1/members") && method === "POST") {
        return jsonResponse(
          { ...MEMBER_1, id: "mem-2", user_id: "user-2", email: "dev@example.com", role: "member" },
          201,
        );
      }
      if (url.endsWith("/projects/proj-1/members/user-1") && method === "PATCH") {
        return jsonResponse({ detail: "Cannot demote the last owner." }, 409);
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <ProjectSettingsPage
        project={PROJECT}
        role="owner"
        initialTab="members"
        onProjectUpdated={vi.fn()}
        onProjectDeleted={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("Owner User")).toBeInTheDocument();
    });
    expect(screen.getByText(/no invitation email is sent/i)).toBeInTheDocument();

    // Attempt to demote last owner -> shows 409 error
    fireEvent.change(screen.getByLabelText(/role for owner@example.com/i), {
      target: { value: "admin" },
    });
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/cannot demote the last owner/i);
    });

    // Add existing user
    fireEvent.click(screen.getByRole("button", { name: /add member/i }));
    const addDialog = within(screen.getByRole("dialog"));
    fireEvent.change(addDialog.getByLabelText(/registered user email/i), {
      target: { value: "dev@example.com" },
    });
    fireEvent.click(addDialog.getByRole("button", { name: /^add member$/i }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("creates an API key, displays plaintext once, clears it on close, and revokes keys", async () => {
    const rawSecret = "tl_dev_abc123_supersecretvalue";
    const createdResp: AgentAPIKeyCreateResponse = {
      ...KEY_1,
      id: "key-2",
      name: "new-runner",
      api_key: rawSecret,
    };

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.includes("/projects/proj-1/agents?") && method === "GET") {
        return jsonResponse({ items: [AGENT_SUMMARY], total: 1, limit: 100, offset: 0 });
      }
      if (url.includes("/api-keys") && method === "GET") {
        return jsonResponse({ items: [KEY_1], total: 1, limit: 20, offset: 0 });
      }
      if (url.endsWith("/api-keys") && method === "POST") {
        return jsonResponse(createdResp, 201);
      }
      if (url.endsWith("/api-keys/key-1") && method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      return jsonResponse({ detail: "Not found" }, 404);
    });

    render(
      <ProjectSettingsPage
        project={PROJECT}
        role="admin"
        initialTab="api-keys"
        onProjectUpdated={vi.fn()}
        onProjectDeleted={vi.fn()}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText("runner-key")).toBeInTheDocument();
    });

    // Create key -> one-time secret modal appears
    fireEvent.click(screen.getByRole("button", { name: /create api key/i }));
    fireEvent.change(screen.getByLabelText(/key name/i), { target: { value: "new-runner" } });
    fireEvent.click(screen.getByRole("button", { name: /^create key$/i }));

    await waitFor(() => {
      expect(screen.getByText(rawSecret)).toBeInTheDocument();
    });
    expect(screen.getByText(/shown only once/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /copy key/i })).toBeInTheDocument();
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);

    // Close modal -> plaintext secret is cleared from DOM/state
    fireEvent.click(screen.getByRole("button", { name: /i have saved this key/i }));
    await waitFor(() => {
      expect(screen.queryByText(rawSecret)).not.toBeInTheDocument();
    });

    // Revoke existing key
    fireEvent.click(screen.getByRole("button", { name: /^revoke$/i }));
    await waitFor(() => screen.getByRole("dialog"));
    fireEvent.click(screen.getByRole("button", { name: /revoke key/i }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/projects/proj-1/agents/agent-1/api-keys/key-1",
        expect.objectContaining({ method: "DELETE" }),
      );
    });
  });
});
