import type {
  CreateProjectPayload,
  PaginatedResponse,
  Project,
  UpdateProjectPayload,
} from "../types/project";
import { apiRequest } from "./api";

export const projectService = {
  async listProjects(limit = 50, offset = 0): Promise<PaginatedResponse<Project>> {
    const query = new URLSearchParams({
      limit: String(limit),
      offset: String(offset),
    }).toString();
    return apiRequest<PaginatedResponse<Project>>(`/projects?${query}`, { method: "GET" });
  },

  async getProject(projectId: string): Promise<Project> {
    return apiRequest<Project>(`/projects/${encodeURIComponent(projectId)}`, { method: "GET" });
  },

  async createProject(payload: CreateProjectPayload): Promise<Project> {
    return apiRequest<Project>("/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async updateProject(projectId: string, payload: UpdateProjectPayload): Promise<Project> {
    return apiRequest<Project>(`/projects/${encodeURIComponent(projectId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  async deleteProject(projectId: string): Promise<void> {
    return apiRequest<void>(`/projects/${encodeURIComponent(projectId)}`, {
      method: "DELETE",
    });
  },
};
