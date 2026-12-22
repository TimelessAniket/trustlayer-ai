import type { TokenResponse } from "../types/auth";

const CSRF_COOKIE_NAME = "trustlayer_csrf_token";
const API_PREFIX = "/api/v1";

// Resolve API origin from Vite env; empty string in dev routes through Vite's /api proxy
// so HttpOnly cookies remain cleanly same-origin.
const RAW_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").trim().replace(/\/+$/, "");
const API_BASE_URL = RAW_BASE_URL && !import.meta.env.DEV ? RAW_BASE_URL : "";

// Access token lives strictly in module memory — never localStorage or sessionStorage.
let inMemoryAccessToken: string | null = null;
let singleFlightRefresh: Promise<string | null> | null = null;
let onSessionInvalidated: (() => void) | null = null;

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(message: string, status: number, code = "api_error") {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

export function isAbortError(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  return (error as { name?: string }).name === "AbortError";
}

export function setAccessToken(token: string | null): void {
  inMemoryAccessToken = token;
}

export function getAccessToken(): string | null {
  return inMemoryAccessToken;
}

export function registerSessionInvalidatedHandler(handler: (() => void) | null): void {
  onSessionInvalidated = handler;
}

export function readCsrfCookie(): string | null {
  const prefix = `${CSRF_COOKIE_NAME}=`;
  const parts = document.cookie.split(";");
  for (const part of parts) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      const value = trimmed.slice(prefix.length);
      return value ? decodeURIComponent(value) : null;
    }
  }
  return null;
}

function buildUrl(path: string): string {
  const normalized = path.startsWith("/") ? path : `/${path}`;
  return `${API_BASE_URL}${API_PREFIX}${normalized}`;
}

function extractSafeErrorMessage(status: number, body: unknown): { message: string; code: string } {
  if (status === 401) {
    return { message: "Authentication required. Please sign in again.", code: "unauthorized" };
  }
  if (status === 403) {
    return { message: "You do not have permission to perform this action.", code: "forbidden" };
  }
  if (status === 404) {
    return { message: "The requested resource was not found.", code: "not_found" };
  }
  if (status === 429) {
    return { message: "Too many attempts. Please wait and try again.", code: "rate_limited" };
  }
  if (status === 503) {
    return {
      message: "Service is temporarily unavailable. Please try again shortly.",
      code: "service_unavailable",
    };
  }

  if (body && typeof body === "object") {
    const record = body as Record<string, unknown>;
    const code = typeof record.code === "string" && record.code.trim() ? record.code : "api_error";
    if (typeof record.detail === "string" && record.detail.trim()) {
      return { message: record.detail.trim(), code };
    }
    if (status === 422 && Array.isArray(record.detail) && record.detail.length > 0) {
      const messages = record.detail
        .slice(0, 3)
        .map((item) => {
          if (item && typeof item === "object" && "msg" in item) {
            return String((item as Record<string, unknown>).msg);
          }
          return "";
        })
        .filter(Boolean);
      if (messages.length > 0) {
        return { message: messages.join(" "), code: "validation_error" };
      }
    }
  }

  return { message: `Request failed (HTTP ${status}).`, code: "api_error" };
}

async function parseJsonSafely(response: Response): Promise<unknown> {
  const contentType = response.headers.get("content-type") ?? "";
  if (!contentType.includes("application/json")) return null;
  try {
    return await response.json();
  } catch {
    return null;
  }
}

export async function refreshAccessToken(): Promise<string | null> {
  // Single-flight coordinator prevents duplicate concurrent refresh storms.
  if (singleFlightRefresh) {
    return singleFlightRefresh;
  }

  const csrfToken = readCsrfCookie();
  if (!csrfToken) {
    setAccessToken(null);
    return null;
  }

  singleFlightRefresh = (async () => {
    try {
      const response = await fetch(buildUrl("/auth/refresh"), {
        method: "POST",
        credentials: "include",
        headers: {
          "X-Client-Type": "browser",
          "X-CSRF-Token": csrfToken,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({}),
      });
      if (!response.ok) {
        setAccessToken(null);
        return null;
      }
      const data = (await parseJsonSafely(response)) as TokenResponse | null;
      if (!data?.access_token) {
        setAccessToken(null);
        return null;
      }
      setAccessToken(data.access_token);
      return data.access_token;
    } catch {
      setAccessToken(null);
      return null;
    } finally {
      singleFlightRefresh = null;
    }
  })();

  return singleFlightRefresh;
}

export interface RequestOptions extends Omit<RequestInit, "headers"> {
  headers?: Record<string, string>;
  skipAuth?: boolean;
  includeCsrf?: boolean;
  _retried?: boolean;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { skipAuth = false, includeCsrf = false, _retried = false, headers = {}, ...rest } = options;

  const finalHeaders: Record<string, string> = {
    "X-Client-Type": "browser",
    ...headers,
  };

  if (rest.body !== undefined && !finalHeaders["Content-Type"]) {
    finalHeaders["Content-Type"] = "application/json";
  }

  if (!skipAuth && inMemoryAccessToken) {
    finalHeaders.Authorization = `Bearer ${inMemoryAccessToken}`;
  }

  if (includeCsrf) {
    const csrf = readCsrfCookie();
    if (csrf) {
      finalHeaders["X-CSRF-Token"] = csrf;
    }
  }

  const response = await fetch(buildUrl(path), {
    ...rest,
    headers: finalHeaders,
    credentials: "include",
  });

  if (response.status === 401 && !skipAuth && !_retried) {
    const newToken = await refreshAccessToken();
    if (newToken) {
      return apiRequest<T>(path, { ...options, _retried: true });
    }
    setAccessToken(null);
    onSessionInvalidated?.();
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const body = await parseJsonSafely(response);
  if (!response.ok) {
    // Preserve backend generic message on login 401 so callers get accurate UX copy.
    if (response.status === 401 && skipAuth && body && typeof body === "object") {
      const detail = (body as Record<string, unknown>).detail;
      if (typeof detail === "string" && detail.trim()) {
        throw new ApiError(detail.trim(), 401, "unauthorized");
      }
    }
    const { message, code } = extractSafeErrorMessage(response.status, body);
    throw new ApiError(message, response.status, code);
  }

  return body as T;
}
