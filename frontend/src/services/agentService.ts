import type {
  Agent,
  AgentCreatePayload,
  AgentListParams,
  AgentStatusUpdatePayload,
  AgentSummary,
  AgentUpdatePayload,
} from "../types/agent";
import type { PaginatedResponse } from "../types/project";
import { apiRequest } from "./api";

function buildQuery(params: Record<string, string | number | boolean | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") {
      search.set(key, String(value));
    }
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

export const agentService = {
  async listAgents(
    projectId: string,
    params: AgentListParams = {},
  ): Promise<PaginatedResponse<AgentSummary>> {
    const query = buildQuery({
      framework: params.framework,
      is_active: params.is_active,
      search: params.search,
      limit: params.limit,
      offset: params.offset,
    });
    return apiRequest<PaginatedResponse<AgentSummary>>(
      `/projects/${encodeURIComponent(projectId)}/agents${query}`,
      { method: "GET" },
    );
  },

  async getAgent(agentId: string): Promise<Agent> {
    return apiRequest<Agent>(`/agents/${encodeURIComponent(agentId)}`, { method: "GET" });
  },

  async createAgent(projectId: string, payload: AgentCreatePayload): Promise<Agent> {
    return apiRequest<Agent>(`/projects/${encodeURIComponent(projectId)}/agents`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async updateAgent(agentId: string, payload: AgentUpdatePayload): Promise<Agent> {
    return apiRequest<Agent>(`/agents/${encodeURIComponent(agentId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  async updateAgentStatus(agentId: string, payload: AgentStatusUpdatePayload): Promise<Agent> {
    return apiRequest<Agent>(`/agents/${encodeURIComponent(agentId)}/status`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  async deleteAgent(agentId: string): Promise<void> {
    return apiRequest<void>(`/agents/${encodeURIComponent(agentId)}`, {
      method: "DELETE",
    });
  },
};
