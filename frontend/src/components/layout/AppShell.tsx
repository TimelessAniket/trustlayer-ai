import { useState } from "react";
import type { ReactNode } from "react";

import type { ProjectSection } from "../../lib/router";
import type { User } from "../../types/auth";
import type { Project } from "../../types/project";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";

export interface AppShellProps {
  user: User | null;
  projects: Project[];
  selectedProjectId: string;
  activeSection: ProjectSection | null;
  onSelectProject: (projectId: string) => void;
  onNavigate: (to: string) => void;
  onLogout: () => void;
  onLogoutAll: () => void;
  loadingProjects?: boolean;
  signingOut?: boolean;
  children: ReactNode;
}

export function AppShell({
  user,
  projects,
  selectedProjectId,
  activeSection,
  onSelectProject,
  onNavigate,
  onLogout,
  onLogoutAll,
  loadingProjects = false,
  signingOut = false,
  children,
}: AppShellProps) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const activeProject = projects.find((project) => project.id === selectedProjectId) ?? null;

  return (
    <div className="flex min-h-screen bg-slate-950 text-slate-100">
      <Sidebar
        projects={projects}
        selectedProjectId={selectedProjectId}
        activeSection={activeSection}
        onSelectProject={onSelectProject}
        onNavigate={onNavigate}
        open={sidebarOpen}
        onClose={() => setSidebarOpen(false)}
        loadingProjects={loadingProjects}
      />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar
          user={user}
          activeProject={activeProject}
          onOpenMenu={() => setSidebarOpen(true)}
          onLogout={onLogout}
          onLogoutAll={onLogoutAll}
          signingOut={signingOut}
        />
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6 lg:px-8">
          {children}
        </main>
      </div>
    </div>
  );
}
