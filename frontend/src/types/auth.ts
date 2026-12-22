export { ROLE_RANK, hasMinRole } from "./project";
export type {
  CreateProjectPayload,
  PaginatedResponse,
  Project,
  ProjectRole,
  UpdateProjectPayload,
} from "./project";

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

export interface RegisterPayload {
  email: string;
  password: string;
  full_name?: string | null;
}

export interface LoginPayload {
  email: string;
  password: string;
}
