import type { User } from "../../types/auth";
import type { Project } from "../../types/project";
import { Button } from "../ui/Button";
import { StatusBadge } from "../ui/StatusBadge";

export interface TopBarProps {
  user: User | null;
  activeProject: Project | null;
  onOpenMenu: () => void;
  onLogout: () => void;
  onLogoutAll: () => void;
  signingOut?: boolean;
}

export function TopBar({
  user,
  activeProject,
  onOpenMenu,
  onLogout,
  onLogoutAll,
  signingOut = false,
}: TopBarProps) {
  return (
    <header className="sticky top-0 z-20 flex h-16 items-center justify-between gap-4 border-b border-slate-800 bg-slate-900/80 px-4 backdrop-blur-sm sm:px-6">
      <div className="flex min-w-0 items-center gap-3">
        <button
          type="button"
          onClick={onOpenMenu}
          aria-label="Open navigation menu"
          className="rounded-lg border border-slate-700 bg-slate-900 p-1.5 text-slate-300 hover:border-slate-500 hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-400 lg:hidden"
        >
          <svg
            className="h-5 w-5"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth={1.75}
            aria-hidden="true"
          >
            <path strokeLinecap="round" strokeLinejoin="round" d="M3.75 6.75h16.5M3.75 12h16.5m-16.5 5.25h16.5" />
          </svg>
        </button>

        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-white">
            {activeProject ? activeProject.name : "TrustLayer Workspace"}
          </p>
          {activeProject?.current_user_role && (
            <div className="mt-0.5 flex items-center gap-1.5">
              <StatusBadge status={activeProject.current_user_role} className="text-[10px]" />
            </div>
          )}
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-3">
        <div className="hidden text-right sm:block">
          <p className="text-xs font-medium text-white">{user?.full_name || user?.email}</p>
          {user?.full_name && <p className="text-[11px] text-slate-400">{user.email}</p>}
        </div>
        <Button variant="secondary" size="sm" disabled={signingOut} onClick={onLogout}>
          Sign out
        </Button>
        <Button variant="danger" size="sm" disabled={signingOut} onClick={onLogoutAll}>
          Sign out all
        </Button>
      </div>
    </header>
  );
}
