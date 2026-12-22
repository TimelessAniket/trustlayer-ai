import { useCallback, useEffect, useState } from "react";

export type ProjectSection = "overview" | "traces" | "evaluations" | "agents" | "settings";

export type AppRoute =
  | { kind: "login" }
  | { kind: "register" }
  | { kind: "root" }
  | { kind: "project"; projectId: string; section: "overview" }
  | { kind: "project"; projectId: string; section: "traces" }
  | { kind: "trace-detail"; projectId: string; traceId: string }
  | { kind: "project"; projectId: string; section: "evaluations" }
  | { kind: "project"; projectId: string; section: "agents" }
  | { kind: "project"; projectId: string; section: "settings" }
  | { kind: "not-found"; pathname: string };

export function projectSectionPath(projectId: string, section: ProjectSection): string {
  return `/projects/${encodeURIComponent(projectId)}/${section}`;
}

export function traceDetailPath(projectId: string, traceId: string): string {
  return `/projects/${encodeURIComponent(projectId)}/traces/${encodeURIComponent(traceId)}`;
}

function safeDecodeSegment(segment: string): string | null {
  try {
    const decoded = decodeURIComponent(segment);
    return decoded && !decoded.includes("/") ? decoded : null;
  } catch {
    return null;
  }
}

export function parseRoute(pathname: string): AppRoute {
  const clean = pathname.split("?")[0]?.split("#")[0] || "/";
  const normalized = clean.length > 1 && clean.endsWith("/") ? clean.slice(0, -1) : clean;

  if (normalized === "/" || normalized === "") return { kind: "root" };
  if (normalized === "/login") return { kind: "login" };
  if (normalized === "/register") return { kind: "register" };

  const segments = normalized.split("/").filter(Boolean);
  if (segments[0] === "projects" && segments.length >= 2) {
    const projectId = safeDecodeSegment(segments[1]);
    if (!projectId) return { kind: "not-found", pathname: normalized };

    if (segments.length === 2) {
      return { kind: "project", projectId, section: "overview" };
    }

    const section = segments[2];
    if (segments.length === 3) {
      if (
        section === "overview" ||
        section === "traces" ||
        section === "evaluations" ||
        section === "agents" ||
        section === "settings"
      ) {
        return { kind: "project", projectId, section };
      }
    }

    if (segments.length === 4 && section === "traces") {
      const traceId = safeDecodeSegment(segments[3]);
      if (traceId) {
        return { kind: "trace-detail", projectId, traceId };
      }
    }
  }

  return { kind: "not-found", pathname: normalized };
}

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
