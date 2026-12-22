import { createContext, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

import { registerSessionInvalidatedHandler, setAccessToken } from "../services/api";
import { authService } from "../services/authService";
import type { LoginPayload, RegisterPayload, User } from "../types/auth";

export interface AuthContextValue {
  user: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  login: (payload: LoginPayload) => Promise<User>;
  register: (payload: RegisterPayload) => Promise<User>;
  logout: () => Promise<void>;
  logoutAll: () => Promise<void>;
  refreshSession: () => Promise<User | null>;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const restorePromiseRef = useRef<Promise<User | null> | null>(null);

  const clearSession = useCallback(() => {
    setAccessToken(null);
    setUser(null);
  }, []);

  useEffect(() => {
    registerSessionInvalidatedHandler(clearSession);
    return () => registerSessionInvalidatedHandler(null);
  }, [clearSession]);

  const refreshSession = useCallback(async (): Promise<User | null> => {
    const restored = await authService.restoreSession();
    setUser(restored);
    return restored;
  }, []);

  useEffect(() => {
    let active = true;
    if (!restorePromiseRef.current) {
      restorePromiseRef.current = authService.restoreSession();
    }
    void restorePromiseRef.current
      .then((restored) => {
        if (active) setUser(restored);
      })
      .catch(() => {
        if (active) setUser(null);
      })
      .finally(() => {
        if (active) setIsLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async (payload: LoginPayload): Promise<User> => {
    const authenticatedUser = await authService.login(payload);
    setUser(authenticatedUser);
    return authenticatedUser;
  }, []);

  const register = useCallback(async (payload: RegisterPayload): Promise<User> => {
    return authService.register(payload);
  }, []);

  const logout = useCallback(async (): Promise<void> => {
    try {
      await authService.logout();
    } finally {
      setUser(null);
    }
  }, []);

  const logoutAll = useCallback(async (): Promise<void> => {
    try {
      await authService.logoutAll();
    } finally {
      setUser(null);
    }
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      isAuthenticated: user !== null,
      isLoading,
      login,
      register,
      logout,
      logoutAll,
      refreshSession,
    }),
    [user, isLoading, login, register, logout, logoutAll, refreshSession],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
