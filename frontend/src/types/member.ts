import type { ProjectRole } from "./project";

export interface ProjectMember {
  id: string;
  project_id: string;
  user_id: string;
  email: string;
  full_name: string | null;
  role: ProjectRole;
  invited_by_user_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectMemberAddPayload {
  email: string;
  role?: ProjectRole;
}

export interface ProjectMemberRoleUpdatePayload {
  role: ProjectRole;
}

export interface ProjectMemberListParams {
  limit?: number;
  offset?: number;
}
