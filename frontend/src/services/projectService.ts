import type { CreateProjectPayload, PaginatedResponse, Project } from "../types/auth";
import { apiRequest } from "./api";

export const projectService = {
  async listProjects(limit = 50, offset = 0): Promise<PaginatedResponse<Project>> {
    return apiRequest<PaginatedResponse<Project>>(
      `/projects?limit=${encodeURIComponent(limit)}&offset=${encodeURIComponent(offset)}`,
      { method: "GET" },
    );
  },

  async createProject(payload: CreateProjectPayload): Promise<Project> {
    return apiRequest<Project>("/projects", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
};
