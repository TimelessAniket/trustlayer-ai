import type {
  LoginPayload,
  LoginResponse,
  LogoutAllResponse,
  LogoutResponse,
  RegisterPayload,
  User,
} from "../types/auth";
import { apiRequest, refreshAccessToken, setAccessToken } from "./api";

export const authService = {
  async login(payload: LoginPayload): Promise<User> {
    const data = await apiRequest<LoginResponse>("/auth/login", {
      method: "POST",
      skipAuth: true,
      body: JSON.stringify(payload),
    });
    setAccessToken(data.access_token);
    return data.user;
  },

  async register(payload: RegisterPayload): Promise<User> {
    return apiRequest<User>("/auth/register", {
      method: "POST",
      skipAuth: true,
      body: JSON.stringify(payload),
    });
  },

  async getMe(): Promise<User> {
    return apiRequest<User>("/auth/me", {
      method: "GET",
    });
  },

  async restoreSession(): Promise<User | null> {
    const token = await refreshAccessToken();
    if (!token) {
      return null;
    }
    try {
      return await authService.getMe();
    } catch {
      setAccessToken(null);
      return null;
    }
  },

  async logout(): Promise<void> {
    try {
      await apiRequest<LogoutResponse>("/auth/logout", {
        method: "POST",
        skipAuth: true,
        includeCsrf: true,
        body: JSON.stringify({}),
      });
    } finally {
      setAccessToken(null);
    }
  },

  async logoutAll(): Promise<LogoutAllResponse> {
    try {
      return await apiRequest<LogoutAllResponse>("/auth/logout-all", {
        method: "POST",
        includeCsrf: true,
      });
    } finally {
      setAccessToken(null);
    }
  },
};
