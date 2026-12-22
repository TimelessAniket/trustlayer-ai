export type TraceStatus = "running" | "completed" | "failed";
export type SpanType = "agent" | "llm" | "tool" | "chain" | "custom";
export type TraceSortBy = "created_at" | "start_time";
export type SortOrder = "asc" | "desc";

export interface TraceSummary {
  id: string;
  agent_id: string;
  project_id: string;
  external_trace_id: string | null;
  status: TraceStatus;
  error_message: string | null;
  start_time: string;
  end_time: string | null;
  total_latency_ms: number | null;
  created_at: string;
}

export interface TraceDetail extends TraceSummary {
  input_data: Record<string, unknown> | null;
  output_data: Record<string, unknown> | null;
  span_count: number;
  evaluation_run_count: number;
}

export interface SpanNode {
  id: string;
  trace_id: string;
  parent_span_id: string | null;
  name: string;
  span_type: SpanType | string;
  status: TraceStatus | string;
  input_data: Record<string, unknown> | null;
  output_data: Record<string, unknown> | null;
  metadata: Record<string, unknown>;
  start_time: string;
  end_time: string | null;
  latency_ms: number | null;
  children: SpanNode[];
}

export interface TraceSpansResponse {
  trace_id: string;
  total: number;
  items: SpanNode[];
}

export interface LLMCall {
  id: string;
  span_id: string;
  provider: string;
  model_name: string;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost: string | null;
  latency_ms: number | null;
  request_metadata: Record<string, unknown>;
  response_metadata: Record<string, unknown>;
  created_at: string;
}

export interface ToolCall {
  id: string;
  span_id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown> | null;
  status: TraceStatus | string;
  error_message: string | null;
  latency_ms: number | null;
  created_at: string;
}

export interface TraceListParams {
  agent_id?: string;
  project_id?: string;
  status?: TraceStatus;
  start_from?: string;
  start_to?: string;
  sort_by?: TraceSortBy;
  sort_order?: SortOrder;
  limit?: number;
  offset?: number;
}

export interface TraceSubresourceParams {
  limit?: number;
  offset?: number;
}
