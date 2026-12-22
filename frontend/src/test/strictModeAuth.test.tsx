import { render, screen, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../App";
import { AuthProvider } from "../context/AuthContext";
import { useAuth } from "../hooks/useAuth";
import { setAccessToken } from "../services/api";
import { authService } from "../services/authService";
import type { User } from "../types/auth";

const SAMPLE_USER: User = {
  id: "11111111-1111-1111-1111-111111111111",
  email: "strict@example.com",
  full_name: "Strict Mode User",
  is_active: true,
  last_login_at: "2026-12-22T10:00:00Z",
  created_at: "2026-12-22T09:00:00Z",
  updated_at: "2026-12-22T10:00:00Z",
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function StatusProbe() {
  const { isLoading, isAuthenticated, user } = useAuth();
  if (isLoading) return <p>loading</p>;
  return (
    <p>
      {isAuthenticated ? `authenticated:${user?.email}` : "unauthenticated"}
    </p>
  );
}

afterEach(() => {
  vi.restoreAllMocks();
  setAccessToken(null);
  document.cookie = "trustlayer_csrf_token=; Path=/; Max-Age=0";
  window.history.replaceState({}, "", "/");
});

describe("AuthContext under React StrictMode", () => {
  it("completes unauthenticated restoration once and redirects App to /login", async () => {
    const restore = deferred<User | null>();
    const spy = vi.spyOn(authService, "restoreSession").mockReturnValue(restore.promise);

    render(
      <StrictMode>
        <App />
      </StrictMode>,
    );

    expect(screen.getByText(/restoring session/i)).toBeInTheDocument();
    expect(spy).toHaveBeenCalledTimes(1);

    restore.resolve(null);

    await waitFor(() => {
      expect(
        screen.getByRole("heading", { name: /sign in to your workspace/i }),
      ).toBeInTheDocument();
      expect(window.location.pathname).toBe("/login");
    });
    expect(spy).toHaveBeenCalledTimes(1);
  });

  it("completes authenticated restoration once without duplicate calls", async () => {
    const restore = deferred<User | null>();
    const spy = vi.spyOn(authService, "restoreSession").mockReturnValue(restore.promise);

    render(
      <StrictMode>
        <AuthProvider>
          <StatusProbe />
        </AuthProvider>
      </StrictMode>,
    );

    expect(screen.getByText("loading")).toBeInTheDocument();
    expect(spy).toHaveBeenCalledTimes(1);

    restore.resolve(SAMPLE_USER);

    await waitFor(() => {
      expect(screen.getByText(`authenticated:${SAMPLE_USER.email}`)).toBeInTheDocument();
    });
    expect(spy).toHaveBeenCalledTimes(1);
  });

  it("clears loading state when restoration rejects", async () => {
    const restore = deferred<User | null>();
    vi.spyOn(authService, "restoreSession").mockReturnValue(restore.promise);

    render(
      <StrictMode>
        <AuthProvider>
          <StatusProbe />
        </AuthProvider>
      </StrictMode>,
    );

    expect(screen.getByText("loading")).toBeInTheDocument();
    restore.reject(new Error("Network failure"));

    await waitFor(() => {
      expect(screen.getByText("unauthenticated")).toBeInTheDocument();
    });
  });

  it("prevents stale state updates after real unmount", async () => {
    const restore = deferred<User | null>();
    vi.spyOn(authService, "restoreSession").mockReturnValue(restore.promise);
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});

    const { unmount } = render(
      <StrictMode>
        <AuthProvider>
          <StatusProbe />
        </AuthProvider>
      </StrictMode>,
    );

    unmount();
    restore.resolve(SAMPLE_USER);
    await restore.promise;
    await Promise.resolve();

    expect(consoleError).not.toHaveBeenCalled();
    consoleError.mockRestore();
  });

  it("does not issue duplicate refresh requests under StrictMode", async () => {
    document.cookie = "trustlayer_csrf_token=nonce.sig; Path=/";
    let refreshCalls = 0;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/refresh")) {
        refreshCalls += 1;
        return new Response(
          JSON.stringify({
            access_token: "fresh-jwt",
            token_type: "bearer",
            expires_in: 900,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/auth/me")) {
        return new Response(JSON.stringify(SAMPLE_USER), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ detail: "not found" }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      });
    });

    render(
      <StrictMode>
        <AuthProvider>
          <StatusProbe />
        </AuthProvider>
      </StrictMode>,
    );

    await waitFor(() => {
      expect(screen.getByText(`authenticated:${SAMPLE_USER.email}`)).toBeInTheDocument();
    });
    expect(refreshCalls).toBe(1);
    fetchMock.mockRestore();
  });
});
