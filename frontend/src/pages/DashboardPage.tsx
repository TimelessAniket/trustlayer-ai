import { useCallback, useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";

import { AppShell } from "../components/layout/AppShell";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { ErrorBoundary } from "../components/ui/ErrorBoundary";
import { Input } from "../components/ui/Input";
import { LoadingSpinner } from "../components/ui/LoadingSpinner";
import { Modal } from "../components/ui/Modal";
import { useAuth } from "../hooks/useAuth";
import { parseRoute, projectSectionPath } from "../lib/router";
import type { ProjectSection } from "../lib/router";
import { ApiError } from "../services/api";
import { projectService } from "../services/projectService";
import type { Project } from "../types/project";
import { AgentsPage } from "./AgentsPage";
import { EvaluationsPage } from "./EvaluationsPage";
import { OverviewPage } from "./OverviewPage";
import { ProjectSettingsPage } from "./ProjectSettingsPage";
import type { SettingsTabId } from "./ProjectSettingsPage";
import { TraceDetailPage } from "./TraceDetailPage";
import { TraceExplorerPage } from "./TraceExplorerPage";

export interface DashboardPageProps {
  pathname?: string;
  onNavigate?: (to: string, options?: { replace?: boolean }) => void;
  onLoggedOut: () => void;
}

export function DashboardPage({ pathname = "/", onNavigate, onLoggedOut }: DashboardPageProps) {
  const { user, logout, logoutAll } = useAuth();
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [loadingProjects, setLoadingProjects] = useState<boolean>(true);
  const [projectsError, setProjectsError] = useState<string | null>(null);
  const [showCreateModal, setShowCreateModal] = useState<boolean>(false);
  const [newProjectName, setNewProjectName] = useState<string>("");
  const [newProjectDesc, setNewProjectDesc] = useState<string>("");
  const [creating, setCreating] = useState<boolean>(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [signingOut, setSigningOut] = useState<boolean>(false);

  const [settingsTab, setSettingsTab] = useState<SettingsTabId>("general");
  const [settingsAgentId, setSettingsAgentId] = useState<string | undefined>(undefined);

  const navigate = useCallback(
    (to: string, options?: { replace?: boolean }) => {
      onNavigate?.(to, options);
    },
    [onNavigate],
  );

  const route = useMemo(() => parseRoute(pathname), [pathname]);
  const activeSection: ProjectSection | null = useMemo(() => {
    if (route.kind === "project") return route.section;
    if (route.kind === "trace-detail") return "traces";
    if (route.kind === "root") return "overview";
    return null;
  }, [route]);

  const loadProjects = useCallback(async () => {
    setLoadingProjects(true);
    setProjectsError(null);
    try {
      const response = await projectService.listProjects(50, 0);
      setProjects(response.items);
      const routeProjectId =
        route.kind === "project" || route.kind === "trace-detail" ? route.projectId : null;
      const matchedFromRoute =
        routeProjectId && response.items.some((p) => p.id === routeProjectId)
          ? routeProjectId
          : null;
      setSelectedProjectId((prev) => {
        if (matchedFromRoute) return matchedFromRoute;
        if (prev && response.items.some((p) => p.id === prev)) return prev;
        return response.items[0]?.id ?? "";
      });
    } catch (err) {
      setProjectsError(
        err instanceof ApiError ? err.message : "Unable to load projects right now.",
      );
    } finally {
      setLoadingProjects(false);
    }
  }, [route]);

  useEffect(() => {
    void loadProjects();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (loadingProjects || projects.length === 0) return;

    if (route.kind === "project" || route.kind === "trace-detail") {
      if (projects.some((p) => p.id === route.projectId)) {
        setSelectedProjectId(route.projectId);
      }
      return;
    }

    if (route.kind === "root" && selectedProjectId) {
      navigate(projectSectionPath(selectedProjectId, "overview"), { replace: true });
    }
  }, [loadingProjects, projects, route, selectedProjectId, navigate]);

  const selectedProject = projects.find((p) => p.id === selectedProjectId) ?? null;
  const role = selectedProject?.current_user_role ?? null;
  const routeProjectMissing =
    !loadingProjects &&
    (route.kind === "project" || route.kind === "trace-detail") &&
    !projects.some((p) => p.id === route.projectId);

  function handleSelectProject(projectId: string) {
    setSelectedProjectId(projectId);
    setSettingsTab("general");
    setSettingsAgentId(undefined);
    const nextSection: ProjectSection = activeSection ?? "overview";
    navigate(projectSectionPath(projectId, nextSection));
  }

  function handleNavigate(to: string) {
    if (!to.endsWith("/settings")) {
      setSettingsTab("general");
      setSettingsAgentId(undefined);
    }
    navigate(to);
  }

  function handleManageApiKeys(agentId: string) {
    if (!selectedProject) return;
    setSettingsTab("api-keys");
    setSettingsAgentId(agentId);
    navigate(projectSectionPath(selectedProject.id, "settings"));
  }

  function handleProjectUpdated(updated: Project) {
    setProjects((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
  }

  function handleProjectDeleted(deletedProjectId: string) {
    setProjects((prev) => {
      const remaining = prev.filter((p) => p.id !== deletedProjectId);
      const next = remaining[0];
      if (next) {
        setSelectedProjectId(next.id);
        navigate(projectSectionPath(next.id, "overview"), { replace: true });
      } else {
        setSelectedProjectId("");
        navigate("/", { replace: true });
      }
      return remaining;
    });
  }

  async function handleCreateProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setCreateError(null);
    const trimmed = newProjectName.trim();
    if (!trimmed) {
      setCreateError("Project name is required.");
      return;
    }
    setCreating(true);
    try {
      const created = await projectService.createProject({
        name: trimmed,
        description: newProjectDesc.trim() || null,
      });
      setProjects((prev) => [created, ...prev]);
      setSelectedProjectId(created.id);
      setNewProjectName("");
      setNewProjectDesc("");
      setShowCreateModal(false);
      navigate(projectSectionPath(created.id, "overview"));
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.message : "Unable to create project.");
    } finally {
      setCreating(false);
    }
  }

  async function handleLogout() {
    setSigningOut(true);
    try {
      await logout();
    } finally {
      setSigningOut(false);
      onLoggedOut();
    }
  }

  async function handleLogoutAll() {
    setSigningOut(true);
    try {
      await logoutAll();
    } finally {
      setSigningOut(false);
      onLoggedOut();
    }
  }

  function renderContent() {
    if (loadingProjects) {
      return (
        <div className="flex min-h-[40vh] items-center justify-center">
          <LoadingSpinner size="lg" label="Loading your projects..." />
        </div>
      );
    }

    if (projectsError) {
      return (
        <ErrorBanner
          title="Unable to load projects"
          message={projectsError}
          onRetry={() => void loadProjects()}
        />
      );
    }

    if (projects.length === 0) {
      return (
        <EmptyState
          title="No accessible projects yet"
          description="Create a new project to start observing agents, traces, and evaluations, or ask a project admin to add your account."
          action={
            <Button variant="primary" size="md" onClick={() => setShowCreateModal(true)}>
              New project
            </Button>
          }
        />
      );
    }

    if (routeProjectMissing) {
      return (
        <EmptyState
          title="Project not found"
          description="The requested project does not exist or your account does not have access to it."
          action={
            selectedProject && (
              <Button
                variant="primary"
                size="sm"
                onClick={() => navigate(projectSectionPath(selectedProject.id, "overview"))}
              >
                Go to active project
              </Button>
            )
          }
        />
      );
    }

    if (route.kind === "not-found") {
      return (
        <EmptyState
          title="Page not found"
          description={`No route matches "${route.pathname}".`}
          action={
            selectedProject && (
              <Button
                variant="primary"
                size="sm"
                onClick={() => navigate(projectSectionPath(selectedProject.id, "overview"))}
              >
                Return to overview
              </Button>
            )
          }
        />
      );
    }

    if (route.kind === "trace-detail" && selectedProject) {
      return (
        <TraceDetailPage
          projectId={selectedProject.id}
          traceId={route.traceId}
          role={role}
          onNavigate={handleNavigate}
        />
      );
    }

    if (route.kind === "project" && selectedProject) {
      if (route.section === "traces") {
        return (
          <TraceExplorerPage
            projectId={selectedProject.id}
            onNavigate={handleNavigate}
          />
        );
      }

      if (route.section === "agents") {
        return (
          <AgentsPage
            projectId={selectedProject.id}
            role={role}
            onManageApiKeys={handleManageApiKeys}
          />
        );
      }

      if (route.section === "settings") {
        return (
          <ProjectSettingsPage
            project={selectedProject}
            role={role}
            initialTab={settingsTab}
            initialAgentId={settingsAgentId}
            onProjectUpdated={handleProjectUpdated}
            onProjectDeleted={handleProjectDeleted}
          />
        );
      }

      if (route.section === "evaluations") {
        return <EvaluationsPage projectId={selectedProject.id} role={role} />;
      }
    }

    if (selectedProject) {
      return (
        <OverviewPage
          project={selectedProject}
          role={role}
          onNavigate={handleNavigate}
          onCreateProject={() => setShowCreateModal(true)}
        />
      );
    }

    return null;
  }

  return (
    <>
      <AppShell
        user={user}
        projects={projects}
        selectedProjectId={selectedProjectId}
        activeSection={activeSection}
        onSelectProject={handleSelectProject}
        onNavigate={handleNavigate}
        onLogout={() => void handleLogout()}
        onLogoutAll={() => void handleLogoutAll()}
        loadingProjects={loadingProjects}
        signingOut={signingOut}
      >
        <ErrorBoundary resetKey={pathname}>{renderContent()}</ErrorBoundary>
      </AppShell>

      <Modal
        open={showCreateModal}
        onClose={() => {
          if (!creating) {
            setShowCreateModal(false);
            setCreateError(null);
          }
        }}
        title="Create project"
        description="Projects isolate agents, traces, evaluations, memberships, and API keys."
      >
        <form id="create-project-form" onSubmit={handleCreateProject} className="space-y-4">
          {createError && <ErrorBanner title="Creation failed" message={createError} />}
          <Input
            id="new-project-name"
            label="Project name"
            type="text"
            required
            maxLength={255}
            disabled={creating}
            value={newProjectName}
            onChange={(e) => setNewProjectName(e.target.value)}
            placeholder="Customer Support Agents"
          />
          <Input
            id="new-project-desc"
            label="Description (optional)"
            type="text"
            disabled={creating}
            value={newProjectDesc}
            onChange={(e) => setNewProjectDesc(e.target.value)}
            placeholder="Evaluation and observability workspace"
          />
          <div className="flex items-center justify-end gap-2 pt-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={creating}
              onClick={() => setShowCreateModal(false)}
            >
              Cancel
            </Button>
            <Button type="submit" variant="primary" size="sm" loading={creating}>
              {creating ? "Creating..." : "Create project"}
            </Button>
          </div>
        </form>
      </Modal>
    </>
  );
}
