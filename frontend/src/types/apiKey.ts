export interface AgentAPIKeyCreatePayload {
  name: string;
  expires_at?: string | null;
}

export interface AgentAPIKey {
  id: string;
  project_id: string;
  agent_id: string;
  name: string;
  key_prefix: string;
  pepper_version: number;
  created_by_user_id: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  revoked_by_user_id: string | null;
  last_used_at: string | null;
  created_at: string;
}

export interface AgentAPIKeyCreateResponse extends AgentAPIKey {
  api_key: string;
}

export interface AgentAPIKeyListParams {
  limit?: number;
  offset?: number;
}
