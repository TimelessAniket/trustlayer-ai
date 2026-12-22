import type {
  AnalyticsQueryParams,
  AnalyticsTrendsParams,
  ProjectAgentsMetrics,
  ProjectAnalyticsSummary,
  ProjectAnalyticsTrends,
} from "../types/analytics";
import { apiRequest } from "./api";

function buildQuery(params: Record<string, string | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") {
      search.set(key, value);
    }
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

export const analyticsService = {
  async getSummary(
    projectId: string,
    params: AnalyticsQueryParams = {},
    signal?: AbortSignal,
  ): Promise<ProjectAnalyticsSummary> {
    const query = buildQuery({
      agent_id: params.agent_id,
      start_from: params.start_from,
      start_to: params.start_to,
    });
    return apiRequest<ProjectAnalyticsSummary>(
      `/projects/${encodeURIComponent(projectId)}/analytics/summary${query}`,
      { method: "GET", signal },
    );
  },

  async getTrends(
    projectId: string,
    params: AnalyticsTrendsParams = {},
    signal?: AbortSignal,
  ): Promise<ProjectAnalyticsTrends> {
    const query = buildQuery({
      bucket: params.bucket,
      agent_id: params.agent_id,
      start_from: params.start_from,
      start_to: params.start_to,
    });
    return apiRequest<ProjectAnalyticsTrends>(
      `/projects/${encodeURIComponent(projectId)}/analytics/trends${query}`,
      { method: "GET", signal },
    );
  },

  async getAgentsMetrics(
    projectId: string,
    params: Pick<AnalyticsQueryParams, "start_from" | "start_to"> = {},
    signal?: AbortSignal,
  ): Promise<ProjectAgentsMetrics> {
    const query = buildQuery({
      start_from: params.start_from,
      start_to: params.start_to,
    });
    return apiRequest<ProjectAgentsMetrics>(
      `/projects/${encodeURIComponent(projectId)}/agents/metrics${query}`,
      { method: "GET", signal },
    );
  },
};
