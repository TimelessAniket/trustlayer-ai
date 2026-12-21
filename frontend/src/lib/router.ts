import { useCallback, useEffect, useState } from "react";

export function sanitizeRedirectPath(raw: string | null | undefined): string {
  if (!raw || typeof raw !== "string") return "/";
  const trimmed = raw.trim();
  // Allow strictly same-origin relative paths; block protocol-relative or auth loops.
  if (!trimmed.startsWith("/") || trimmed.startsWith("//")) return "/";
  if (trimmed.startsWith("/login") || trimmed.startsWith("/register")) return "/";
  return trimmed;
}

export function getNextParamFromLocation(): string {
  const params = new URLSearchParams(window.location.search);
  return sanitizeRedirectPath(params.get("next"));
}

export function usePathname(): {
  pathname: string;
  navigate: (to: string, options?: { replace?: boolean }) => void;
} {
  const [pathname, setPathname] = useState<string>(() => window.location.pathname || "/");

  useEffect(() => {
    const onPopState = () => {
      setPathname(window.location.pathname || "/");
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigate = useCallback((to: string, options?: { replace?: boolean }) => {
    const target = to.startsWith("/") ? to : `/${to}`;
    const current = `${window.location.pathname}${window.location.search}`;
    if (current === target) return;
    if (options?.replace) {
      window.history.replaceState({}, "", target);
    } else {
      window.history.pushState({}, "", target);
    }
    setPathname(window.location.pathname || "/");
  }, []);

  return { pathname, navigate };
}
