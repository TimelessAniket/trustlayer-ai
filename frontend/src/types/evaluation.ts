export type EvaluationStatus = "passed" | "failed" | "warning" | "skipped" | "error";

export type EvaluationRunStatus = "pending" | "running" | "completed" | "failed";

export type EvaluationCategory =
  | "execution_quality"
  | "task_completion"
  | "response_correctness"
  | "tool_accuracy"
  | "security";

export interface CriterionConfig {
  type: string;
  metric_name: string;
  category: EvaluationCategory;
  params: Record<string, unknown>;
  weight: string | number;
}

export interface EvaluationDefinitionCreatePayload {
  agent_id?: string | null;
  name: string;
  version: string;
  description?: string | null;
  criteria: CriterionConfig[];
  is_active?: boolean;
}

export interface EvaluationDefinitionStatusUpdatePayload {
  is_active: boolean;
}

export interface EvaluationDefinitionSummary {
  id: string;
  project_id: string;
  agent_id: string | null;
  name: string;
  version: string;
  description: string | null;
  is_active: boolean;
  criterion_count: number;
  created_at: string;
  updated_at: string;
}

export interface EvaluationDefinition {
  id: string;
  project_id: string;
  agent_id: string | null;
  name: string;
  version: string;
  description: string | null;
  criteria: CriterionConfig[];
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface EvaluationRunCreatePayload {
  trace_id: string;
  definition_id: string;
  idempotency_key?: string | null;
}

export interface EvaluationResult {
  id: string;
  evaluation_run_id: string;
  metric_name: string;
  status: EvaluationStatus | string;
  category: EvaluationCategory | string | null;
  score: string | null;
  passed: boolean | null;
  confidence: string | null;
  explanation: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface EvaluationRunSummary {
  id: string;
  trace_id: string;
  definition_id: string | null;
  evaluator_version: string;
  status: EvaluationRunStatus | string;
  overall_score: string | null;
  error_message: string | null;
  idempotency_key: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  result_count: number;
}

export interface EvaluationRunDetail {
  id: string;
  trace_id: string;
  definition_id: string | null;
  evaluator_version: string;
  status: EvaluationRunStatus | string;
  overall_score: string | null;
  definition_snapshot: Record<string, unknown>;
  category_scores: Record<string, unknown>;
  error_message: string | null;
  idempotency_key: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  results: EvaluationResult[];
}

export interface EvaluationDefinitionListParams {
  agent_id?: string;
  is_active?: boolean;
  name?: string;
  limit?: number;
  offset?: number;
}

export interface EvaluationRunListParams {
  trace_id?: string;
  project_id?: string;
  agent_id?: string;
  definition_id?: string;
  status?: EvaluationRunStatus;
  metric_name?: string;
  passed?: boolean;
  created_from?: string;
  created_to?: string;
  sort_order?: "asc" | "desc";
  limit?: number;
  offset?: number;
}

export interface EvaluationResultListParams {
  metric_name?: string;
  passed?: boolean;
  status?: EvaluationStatus;
  category?: EvaluationCategory;
  limit?: number;
  offset?: number;
}

export interface EvaluatorCatalogItem {
  evaluator_type: string;
  version: string;
  category: EvaluationCategory | string;
  allows_any_category: boolean;
  supported_categories: string[];
  is_deterministic: boolean;
  is_optional: boolean;
  available: boolean;
  description: string;
  required_evidence: Record<string, boolean>;
  params_schema: Record<string, unknown>;
}

export interface EvaluatorCatalogResponse {
  total: number;
  items: EvaluatorCatalogItem[];
}

