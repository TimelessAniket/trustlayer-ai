export type ProjectRole = "owner" | "admin" | "member" | "viewer";

export const ROLE_RANK: Record<ProjectRole, number> = {
  viewer: 1,
  member: 2,
  admin: 3,
  owner: 4,
};

export function hasMinRole(role: ProjectRole | null | undefined, minRole: ProjectRole): boolean {
  if (!role) return false;
  return ROLE_RANK[role] >= ROLE_RANK[minRole];
}

export interface User {
  id: string;
  email: string;
  full_name: string | null;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
}

export interface LoginResponse extends TokenResponse {
  user: User;
}

export interface LogoutResponse {
  revoked: boolean;
}

export interface LogoutAllResponse {
  revoked_count: number;
}

export interface Project {
  id: string;
  name: string;
  description: string | null;
  current_user_role: ProjectRole | null;
  created_at: string;
  updated_at: string;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface RegisterPayload {
  email: string;
  password: string;
  full_name?: string | null;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface CreateProjectPayload {
  name: string;
  description?: string | null;
}
