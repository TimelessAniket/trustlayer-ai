import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";

import { useAuth } from "../hooks/useAuth";
import { ApiError } from "../services/api";
import { projectService } from "../services/projectService";
import { hasMinRole } from "../types/auth";
import type { Project, ProjectRole } from "../types/auth";

function roleBadgeClass(role: ProjectRole | null): string {
  switch (role) {
    case "owner":
      return "border-sky-500/40 bg-sky-950/60 text-sky-300";
    case "admin":
      return "border-indigo-500/40 bg-indigo-950/60 text-indigo-300";
    case "member":
      return "border-emerald-500/40 bg-emerald-950/60 text-emerald-300";
    case "viewer":
      return "border-slate-600 bg-slate-800/80 text-slate-300";
    default:
      return "border-slate-700 bg-slate-900 text-slate-400";
  }
}

export function DashboardPage({ onLoggedOut }: { onLoggedOut: () => void }) {
  const { user, logout, logoutAll } = useAuth();
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [loadingProjects, setLoadingProjects] = useState<boolean>(true);
  const [projectsError, setProjectsError] = useState<string | null>(null);
  const [showCreateForm, setShowCreateForm] = useState<boolean>(false);
  const [newProjectName, setNewProjectName] = useState<string>("");
  const [newProjectDesc, setNewProjectDesc] = useState<string>("");
  const [creating, setCreating] = useState<boolean>(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [signingOut, setSigningOut] = useState<boolean>(false);

  const loadProjects = useCallback(async () => {
    setLoadingProjects(true);
    setProjectsError(null);
    try {
      const response = await projectService.listProjects(50, 0);
      setProjects(response.items);
      setSelectedProjectId((prev) => {
        if (prev && response.items.some((p) => p.id === prev)) return prev;
        return response.items[0]?.id ?? "";
      });
    } catch (err) {
      if (err instanceof ApiError) {
        setProjectsError(err.message);
      } else {
        setProjectsError("Unable to load projects right now.");
      }
    } finally {
      setLoadingProjects(false);
    }
  }, []);

  useEffect(() => {
    void loadProjects();
  }, [loadProjects]);

  const selectedProject = projects.find((p) => p.id === selectedProjectId) ?? null;
  const role = selectedProject?.current_user_role ?? null;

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
      setShowCreateForm(false);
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

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900/70">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div>
            <p className="text-xs font-semibold tracking-widest text-sky-400 uppercase">
              TrustLayer AI
            </p>
            <h1 className="text-lg font-semibold text-white">Governance Workspace</h1>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <div className="text-right">
              <p className="text-sm font-medium text-white">
                {user?.full_name || user?.email}
              </p>
              {user?.full_name && <p className="text-xs text-slate-400">{user.email}</p>}
            </div>
            <button
              type="button"
              disabled={signingOut}
              onClick={() => void handleLogout()}
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-slate-500 hover:text-white disabled:opacity-60"
            >
              Sign out
            </button>
            <button
              type="button"
              disabled={signingOut}
              onClick={() => void handleLogoutAll()}
              className="rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-950/60 disabled:opacity-60"
            >
              Sign out all
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-5xl space-y-6 px-6 py-10">
        <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-6 shadow-xl">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-base font-semibold text-white">Projects</h2>
              <p className="mt-1 text-sm text-slate-400">
                Only projects where your account holds membership are shown.
              </p>
            </div>
            <button
              type="button"
              onClick={() => setShowCreateForm((prev) => !prev)}
              className="rounded-lg bg-sky-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-sky-400"
            >
              {showCreateForm ? "Cancel" : "New project"}
            </button>
          </div>

          {showCreateForm && (
            <form
              onSubmit={handleCreateProject}
              className="mt-4 space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4"
            >
              {createError && (
                <p role="alert" className="text-sm text-rose-300">
                  {createError}
                </p>
              )}
              <div>
                <label
                  htmlFor="new-project-name"
                  className="block text-xs font-medium text-slate-300"
                >
                  Project name
                </label>
                <input
                  id="new-project-name"
                  type="text"
                  required
                  maxLength={255}
                  disabled={creating}
                  value={newProjectName}
                  onChange={(e) => setNewProjectName(e.target.value)}
                  className="mt-1 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-sky-400 focus:outline-none"
                  placeholder="Customer Support Agents"
                />
              </div>
              <div>
                <label
                  htmlFor="new-project-desc"
                  className="block text-xs font-medium text-slate-300"
                >
                  Description <span className="text-slate-500">(optional)</span>
                </label>
                <input
                  id="new-project-desc"
                  type="text"
                  disabled={creating}
                  value={newProjectDesc}
                  onChange={(e) => setNewProjectDesc(e.target.value)}
                  className="mt-1 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-sky-400 focus:outline-none"
                  placeholder="Evaluation and observability workspace"
                />
              </div>
              <button
                type="submit"
                disabled={creating}
                className="rounded-lg bg-sky-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-sky-400 disabled:opacity-60"
              >
                {creating ? "Creating..." : "Create project"}
              </button>
            </form>
          )}

          {loadingProjects ? (
            <p className="mt-6 text-sm text-slate-400">Loading your projects...</p>
          ) : projectsError ? (
            <div
              role="alert"
              className="mt-6 rounded-lg border border-rose-500/40 bg-rose-950/50 px-4 py-3 text-sm text-rose-200"
            >
              {projectsError}
            </div>
          ) : projects.length === 0 ? (
            <div className="mt-6 rounded-xl border border-dashed border-slate-700 bg-slate-950/40 px-6 py-8 text-center">
              <p className="text-sm font-medium text-slate-200">No accessible projects yet</p>
              <p className="mt-1 text-xs text-slate-400">
                Create a new project above or ask a project admin to add your account.
              </p>
            </div>
          ) : (
            <div className="mt-5 space-y-4">
              <div>
                <label
                  htmlFor="project-selector"
                  className="block text-xs font-medium text-slate-400"
                >
                  Active project
                </label>
                <select
                  id="project-selector"
                  value={selectedProjectId}
                  onChange={(e) => setSelectedProjectId(e.target.value)}
                  className="mt-1.5 block w-full max-w-md rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-sky-400 focus:outline-none"
                >
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                      {p.current_user_role ? ` (${p.current_user_role})` : ""}
                    </option>
                  ))}
                </select>
              </div>

              {selectedProject && (
                <div className="rounded-xl border border-slate-800 bg-slate-950/50 p-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="text-base font-semibold text-white">
                        {selectedProject.name}
                      </h3>
                      {selectedProject.description && (
                        <p className="mt-1 text-sm text-slate-400">
                          {selectedProject.description}
                        </p>
                      )}
                    </div>
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold uppercase ${roleBadgeClass(role)}`}
                    >
                      {role ?? "unknown"}
                    </span>
                  </div>

                  <div className="mt-5 grid gap-3 sm:grid-cols-2">
                    <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
                      <p className="text-xs font-semibold text-slate-300 uppercase">
                        Observability
                      </p>
                      <p className="mt-1 text-xs text-slate-400">
                        Read-only access to agents, traces, spans, and evaluation results.
                      </p>
                    </div>

                    {hasMinRole(role, "member") && (
                      <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 p-4">
                        <p className="text-xs font-semibold text-emerald-300 uppercase">
                          Member Actions
                        </p>
                        <p className="mt-1 text-xs text-slate-300">
                          Register/update agents and execute evaluations against traces.
                        </p>
                      </div>
                    )}

                    {hasMinRole(role, "admin") && (
                      <div className="rounded-lg border border-indigo-500/30 bg-indigo-950/20 p-4">
                        <p className="text-xs font-semibold text-indigo-300 uppercase">
                          Admin Controls
                        </p>
                        <p className="mt-1 text-xs text-slate-300">
                          Manage evaluation definitions, agent status, members, and agent API keys.
                        </p>
                      </div>
                    )}

                    {hasMinRole(role, "owner") && (
                      <div className="rounded-lg border border-sky-500/30 bg-sky-950/20 p-4">
                        <p className="text-xs font-semibold text-sky-300 uppercase">
                          Owner Controls
                        </p>
                        <p className="mt-1 text-xs text-slate-300">
                          Manage role changes, member removal, agent deletion, and project
                          deletion.
                        </p>
                      </div>
                    )}
                  </div>

                  <p className="mt-4 text-xs text-slate-500">
                    Role-based visibility is for UX convenience only. All permissions are
                    enforced authoritatively by the TrustLayer backend API.
                  </p>
                </div>
              )}
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
