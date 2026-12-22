import type {
  AgentAPIKey,
  AgentAPIKeyCreatePayload,
  AgentAPIKeyCreateResponse,
  AgentAPIKeyListParams,
} from "../types/apiKey";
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

export const apiKeyService = {
  async listKeys(
    projectId: string,
    agentId: string,
    params: AgentAPIKeyListParams = {},
  ): Promise<PaginatedResponse<AgentAPIKey>> {
    const query = buildQuery({ limit: params.limit, offset: params.offset });
    return apiRequest<PaginatedResponse<AgentAPIKey>>(
      `/projects/${encodeURIComponent(projectId)}/agents/${encodeURIComponent(agentId)}/api-keys${query}`,
      { method: "GET" },
    );
  },

  async createKey(
    projectId: string,
    agentId: string,
    payload: AgentAPIKeyCreatePayload,
  ): Promise<AgentAPIKeyCreateResponse> {
    return apiRequest<AgentAPIKeyCreateResponse>(
      `/projects/${encodeURIComponent(projectId)}/agents/${encodeURIComponent(agentId)}/api-keys`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  async revokeKey(projectId: string, agentId: string, keyId: string): Promise<void> {
    return apiRequest<void>(
      `/projects/${encodeURIComponent(projectId)}/agents/${encodeURIComponent(agentId)}/api-keys/${encodeURIComponent(keyId)}`,
      { method: "DELETE" },
    );
  },
};
