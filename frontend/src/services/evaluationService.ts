import type {
  EvaluationDefinition,
  EvaluationDefinitionCreatePayload,
  EvaluationDefinitionListParams,
  EvaluationDefinitionStatusUpdatePayload,
  EvaluationDefinitionSummary,
  EvaluationResult,
  EvaluationResultListParams,
  EvaluationRunCreatePayload,
  EvaluationRunDetail,
  EvaluationRunListParams,
  EvaluationRunSummary,
  EvaluatorCatalogResponse,
} from "../types/evaluation";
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

export const evaluationService = {
  async listEvaluators(): Promise<EvaluatorCatalogResponse> {
    return apiRequest<EvaluatorCatalogResponse>("/evaluators", { method: "GET" });
  },

  async listDefinitions(
    projectId: string,
    params: EvaluationDefinitionListParams = {},
  ): Promise<PaginatedResponse<EvaluationDefinitionSummary>> {
    const query = buildQuery({
      agent_id: params.agent_id,
      is_active: params.is_active,
      name: params.name,
      limit: params.limit,
      offset: params.offset,
    });
    return apiRequest<PaginatedResponse<EvaluationDefinitionSummary>>(
      `/projects/${encodeURIComponent(projectId)}/evaluation-definitions${query}`,
      { method: "GET" },
    );
  },

  async getDefinition(definitionId: string): Promise<EvaluationDefinition> {
    return apiRequest<EvaluationDefinition>(
      `/evaluation-definitions/${encodeURIComponent(definitionId)}`,
      { method: "GET" },
    );
  },

  async createDefinition(
    projectId: string,
    payload: EvaluationDefinitionCreatePayload,
  ): Promise<EvaluationDefinition> {
    return apiRequest<EvaluationDefinition>(
      `/projects/${encodeURIComponent(projectId)}/evaluation-definitions`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  async updateDefinitionStatus(
    definitionId: string,
    payload: EvaluationDefinitionStatusUpdatePayload,
  ): Promise<EvaluationDefinition> {
    return apiRequest<EvaluationDefinition>(
      `/evaluation-definitions/${encodeURIComponent(definitionId)}/status`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    );
  },

  async runEvaluation(payload: EvaluationRunCreatePayload): Promise<EvaluationRunDetail> {
    return apiRequest<EvaluationRunDetail>("/evaluations", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  async listRuns(
    params: EvaluationRunListParams = {},
  ): Promise<PaginatedResponse<EvaluationRunSummary>> {
    const query = buildQuery({
      trace_id: params.trace_id,
      project_id: params.project_id,
      agent_id: params.agent_id,
      definition_id: params.definition_id,
      status: params.status,
      metric_name: params.metric_name,
      passed: params.passed,
      created_from: params.created_from,
      created_to: params.created_to,
      sort_order: params.sort_order,
      limit: params.limit,
      offset: params.offset,
    });
    return apiRequest<PaginatedResponse<EvaluationRunSummary>>(`/evaluations${query}`, {
      method: "GET",
    });
  },

  async getRun(evaluationRunId: string): Promise<EvaluationRunDetail> {
    return apiRequest<EvaluationRunDetail>(
      `/evaluations/${encodeURIComponent(evaluationRunId)}`,
      { method: "GET" },
    );
  },

  async listRunResults(
    evaluationRunId: string,
    params: EvaluationResultListParams = {},
  ): Promise<PaginatedResponse<EvaluationResult>> {
    const query = buildQuery({
      metric_name: params.metric_name,
      passed: params.passed,
      status: params.status,
      category: params.category,
      limit: params.limit,
      offset: params.offset,
    });
    return apiRequest<PaginatedResponse<EvaluationResult>>(
      `/evaluations/${encodeURIComponent(evaluationRunId)}/results${query}`,
      { method: "GET" },
    );
  },
};
