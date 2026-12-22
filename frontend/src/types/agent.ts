export interface AgentSummary {
  id: string;
  project_id: string;
  name: string;
  description: string | null;
  framework: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface Agent extends AgentSummary {
  configuration: Record<string, unknown>;
}

export interface AgentCreatePayload {
  name: string;
  description?: string | null;
  framework?: string;
  configuration?: Record<string, unknown>;
  is_active?: boolean;
}

export interface AgentUpdatePayload {
  name?: string;
  description?: string | null;
  framework?: string;
  configuration?: Record<string, unknown>;
}

export interface AgentStatusUpdatePayload {
  is_active: boolean;
}

export interface AgentListParams {
  framework?: string;
  is_active?: boolean;
  search?: string;
  limit?: number;
  offset?: number;
}
