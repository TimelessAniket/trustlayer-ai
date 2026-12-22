import type {
  ProjectMember,
  ProjectMemberAddPayload,
  ProjectMemberListParams,
  ProjectMemberRoleUpdatePayload,
} from "../types/member";
import type { PaginatedResponse } from "../types/project";
import { apiRequest } from "./api";

function buildQuery(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) {
      search.set(key, String(value));
    }
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

export const memberService = {
  async listMembers(
    projectId: string,
    params: ProjectMemberListParams = {},
  ): Promise<PaginatedResponse<ProjectMember>> {
    const query = buildQuery({ limit: params.limit, offset: params.offset });
    return apiRequest<PaginatedResponse<ProjectMember>>(
      `/projects/${encodeURIComponent(projectId)}/members${query}`,
      { method: "GET" },
    );
  },

  async addMember(projectId: string, payload: ProjectMemberAddPayload): Promise<ProjectMember> {
    return apiRequest<ProjectMember>(`/projects/${encodeURIComponent(projectId)}/members`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async updateMemberRole(
    projectId: string,
    userId: string,
    payload: ProjectMemberRoleUpdatePayload,
  ): Promise<ProjectMember> {
    return apiRequest<ProjectMember>(
      `/projects/${encodeURIComponent(projectId)}/members/${encodeURIComponent(userId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    );
  },

  async removeMember(projectId: string, userId: string): Promise<void> {
    return apiRequest<void>(
      `/projects/${encodeURIComponent(projectId)}/members/${encodeURIComponent(userId)}`,
      { method: "DELETE" },
    );
  },
};
