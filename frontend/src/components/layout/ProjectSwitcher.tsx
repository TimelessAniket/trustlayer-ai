import type { Project } from "../../types/project";

export interface ProjectSwitcherProps {
  projects: Project[];
  selectedProjectId: string;
  onSelectProject: (projectId: string) => void;
  disabled?: boolean;
}

export function ProjectSwitcher({
  projects,
  selectedProjectId,
  onSelectProject,
  disabled = false,
}: ProjectSwitcherProps) {
  return (
    <div className="w-full">
      <label
        htmlFor="project-switcher"
        className="mb-1 block text-[11px] font-semibold tracking-wider text-slate-500 uppercase"
      >
        Active project
      </label>
      <select
        id="project-switcher"
        aria-label="Active project"
        disabled={disabled || projects.length === 0}
        value={selectedProjectId}
        onChange={(e) => onSelectProject(e.target.value)}
        className="block w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs font-medium text-white transition-colors focus:border-sky-400 focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
      >
        {projects.length === 0 ? (
          <option value="">No projects available</option>
        ) : (
          projects.map((project) => (
            <option key={project.id} value={project.id}>
              {project.name}
              {project.current_user_role ? ` (${project.current_user_role})` : ""}
            </option>
          ))
        )}
      </select>
    </div>
  );
}
