export type AnalyticsBucket = "hour" | "day";

export interface TraceAnalyticsSummary {
  total: number;
  completed: number;
  failed: number;
  running: number;
  terminal_count: number;
  success_rate: string | null;
}

export interface LatencyAnalyticsSummary {
  sample_count: number;
  avg: number | null;
  p50: number | null;
  p95: number | null;
}

export interface TokenAnalyticsSummary {
  llm_call_count: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
}

export interface CostAnalyticsSummary {
  total_estimated_cost: string | null;
  priced_call_count: number;
  total_call_count: number;
}

export interface ToolCallAnalyticsSummary {
  total: number;
  completed: number;
  failed: number;
  running: number;
  terminal_count: number;
  failure_rate: string | null;
}

export interface EvaluationAnalyticsSummary {
  run_count: number;
  scored_run_count: number;
  avg_overall_score: string | null;
}

export interface ProjectAnalyticsSummary {
  project_id: string;
  agent_id: string | null;
  start_from: string | null;
  start_to: string | null;
  traces: TraceAnalyticsSummary;
  latency_ms: LatencyAnalyticsSummary;
  tokens: TokenAnalyticsSummary;
  cost: CostAnalyticsSummary;
  tool_calls: ToolCallAnalyticsSummary;
  evaluations: EvaluationAnalyticsSummary;
}

export interface AnalyticsTrendPoint {
  bucket_start: string;
  trace_count: number;
  completed_count: number;
  failed_count: number;
  running_count: number;
  avg_latency_ms: number | null;
  total_tokens: number;
  total_estimated_cost: string | null;
  priced_call_count: number;
  avg_overall_score: string | null;
  scored_run_count: number;
}

export interface ProjectAnalyticsTrends {
  project_id: string;
  agent_id: string | null;
  bucket: AnalyticsBucket;
  start_from: string | null;
  start_to: string | null;
  items: AnalyticsTrendPoint[];
}

export interface AgentMetricsItem {
  agent_id: string;
  agent_name: string;
  framework: string;
  is_active: boolean;
  trace_count: number;
  completed_count: number;
  failed_count: number;
  running_count: number;
  avg_latency_ms: number | null;
  last_trace_at: string | null;
}

export interface ProjectAgentsMetrics {
  project_id: string;
  start_from: string | null;
  start_to: string | null;
  items: AgentMetricsItem[];
}

export interface AnalyticsQueryParams {
  agent_id?: string;
  start_from?: string;
  start_to?: string;
}

export interface AnalyticsTrendsParams extends AnalyticsQueryParams {
  bucket?: AnalyticsBucket;
}
