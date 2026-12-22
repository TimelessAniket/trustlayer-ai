import type { PaginatedResponse } from "../types/project";
import type {
  LLMCall,
  ToolCall,
  TraceDetail,
  TraceListParams,
  TraceSpansResponse,
  TraceSubresourceParams,
  TraceSummary,
} from "../types/trace";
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

export const traceService = {
  async listTraces(
    params: TraceListParams = {},
    signal?: AbortSignal,
  ): Promise<PaginatedResponse<TraceSummary>> {
    const query = buildQuery({
      agent_id: params.agent_id,
      project_id: params.project_id,
      status: params.status,
      start_from: params.start_from,
      start_to: params.start_to,
      sort_by: params.sort_by,
      sort_order: params.sort_order,
      limit: params.limit,
      offset: params.offset,
    });
    return apiRequest<PaginatedResponse<TraceSummary>>(`/traces${query}`, {
      method: "GET",
      signal,
    });
  },

  async getTrace(traceId: string): Promise<TraceDetail> {
    return apiRequest<TraceDetail>(`/traces/${encodeURIComponent(traceId)}`, { method: "GET" });
  },

  async getTraceSpans(traceId: string): Promise<TraceSpansResponse> {
    return apiRequest<TraceSpansResponse>(`/traces/${encodeURIComponent(traceId)}/spans`, {
      method: "GET",
    });
  },

  async listTraceLLMCalls(
    traceId: string,
    params: TraceSubresourceParams = {},
  ): Promise<PaginatedResponse<LLMCall>> {
    const query = buildQuery({ limit: params.limit, offset: params.offset });
    return apiRequest<PaginatedResponse<LLMCall>>(
      `/traces/${encodeURIComponent(traceId)}/llm-calls${query}`,
      { method: "GET" },
    );
  },

  async listTraceToolCalls(
    traceId: string,
    params: TraceSubresourceParams = {},
  ): Promise<PaginatedResponse<ToolCall>> {
    const query = buildQuery({ limit: params.limit, offset: params.offset });
    return apiRequest<PaginatedResponse<ToolCall>>(
      `/traces/${encodeURIComponent(traceId)}/tool-calls${query}`,
      { method: "GET" },
    );
  },
};
