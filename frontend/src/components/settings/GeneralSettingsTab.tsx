import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { ApiError } from "../../services/api";
import { projectService } from "../../services/projectService";
import { hasMinRole } from "../../types/project";
import type { Project, ProjectRole } from "../../types/project";
import { Button } from "../ui/Button";
import { Card } from "../ui/Card";
import { ErrorBanner } from "../ui/ErrorBanner";
import { Input } from "../ui/Input";
import { Modal } from "../ui/Modal";
import { StatusBadge } from "../ui/StatusBadge";

export interface GeneralSettingsTabProps {
  project: Project;
  role: ProjectRole | null;
  onProjectUpdated: (updated: Project) => void;
  onProjectDeleted: (projectId: string) => void;
}

export function GeneralSettingsTab({
  project,
  role,
  onProjectUpdated,
  onProjectDeleted,
}: GeneralSettingsTabProps) {
  const canUpdate = hasMinRole(role, "admin");
  const canDelete = hasMinRole(role, "owner");

  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description ?? "");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState<string | null>(null);

  const [deleteOpen, setDeleteOpen] = useState(false);
  const [confirmName, setConfirmName] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    setName(project.name);
    setDescription(project.description ?? "");
    setSaveError(null);
    setSaveSuccess(null);
  }, [project.id, project.name, project.description]);

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving || !canUpdate) return;
    setSaveError(null);
    setSaveSuccess(null);

    const trimmed = name.trim();
    if (!trimmed) {
      setSaveError("Project name is required.");
      return;
    }

    setSaving(true);
    try {
      const updated = await projectService.updateProject(project.id, {
        name: trimmed,
        description: description.trim() || null,
      });
      // Backend PATCH /projects/{id} omits current_user_role; preserve existing role.
      onProjectUpdated({
        ...updated,
        current_user_role: updated.current_user_role ?? project.current_user_role,
      });
      setSaveSuccess("Project settings saved.");
    } catch (err) {
      setSaveError(err instanceof ApiError ? err.message : "Unable to update project.");
    } finally {
      setSaving(false);
    }
  }

  async function handleConfirmDelete() {
    if (deleting || !canDelete) return;
    if (confirmName.trim() !== project.name) {
      setDeleteError("Type the exact project name to confirm deletion.");
      return;
    }

    setDeleting(true);
    setDeleteError(null);
    try {
      await projectService.deleteProject(project.id);
      setDeleteOpen(false);
      onProjectDeleted(project.id);
    } catch (err) {
      setDeleteError(err instanceof ApiError ? err.message : "Unable to delete project.");
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div className="space-y-6">
      <Card padding="lg">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-4">
          <div>
            <h2 className="text-sm font-semibold text-white">General Information</h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Project ID: <span className="font-mono text-slate-300">{project.id}</span>
            </p>
          </div>
          {role && <StatusBadge status={role} />}
        </div>

        <form onSubmit={handleSave} className="mt-5 max-w-xl space-y-4">
          {saveError && <ErrorBanner title="Update failed" message={saveError} />}
          {saveSuccess && (
            <p
              role="status"
              className="rounded-lg border border-emerald-500/40 bg-emerald-950/40 px-3 py-2 text-xs text-emerald-200"
            >
              {saveSuccess}
            </p>
          )}

          <Input
            id="settings-project-name"
            label="Project name"
            type="text"
            required
            maxLength={255}
            disabled={!canUpdate || saving}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />

          <Input
            id="settings-project-description"
            label="Description (optional)"
            type="text"
            disabled={!canUpdate || saving}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Evaluation and observability workspace"
          />

          {canUpdate ? (
            <Button type="submit" variant="primary" size="sm" loading={saving}>
              {saving ? "Saving..." : "Save changes"}
            </Button>
          ) : (
            <p className="text-xs text-slate-500">
              Admin or owner role is required to update project details.
            </p>
          )}
        </form>
      </Card>

      {canDelete && (
        <Card padding="lg" className="border-rose-500/30 bg-rose-950/10">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="text-sm font-semibold text-rose-200">Danger Zone</h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Permanently delete this project and all associated agents, traces, evaluations,
                memberships, and API keys.
              </p>
            </div>
            <Button
              variant="danger"
              size="sm"
              onClick={() => {
                setConfirmName("");
                setDeleteError(null);
                setDeleteOpen(true);
              }}
            >
              Delete project
            </Button>
          </div>
        </Card>
      )}

      <Modal
        open={deleteOpen}
        onClose={() => {
          if (!deleting) setDeleteOpen(false);
        }}
        title="Delete project"
        description="This action cannot be undone. All child records will be permanently removed."
      >
        <div className="space-y-4">
          {deleteError && <ErrorBanner title="Deletion failed" message={deleteError} />}
          <p className="text-xs text-slate-300">
            Type <span className="font-semibold text-white">{project.name}</span> to confirm:
          </p>
          <Input
            id="confirm-delete-project-name"
            label="Project name confirmation"
            type="text"
            disabled={deleting}
            value={confirmName}
            onChange={(e) => setConfirmName(e.target.value)}
            placeholder={project.name}
          />
          <div className="flex items-center justify-end gap-2 pt-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={deleting}
              onClick={() => setDeleteOpen(false)}
            >
              Cancel
            </Button>
            <Button
              variant="danger"
              size="sm"
              loading={deleting}
              disabled={confirmName.trim() !== project.name}
              onClick={() => void handleConfirmDelete()}
            >
              {deleting ? "Deleting..." : "Confirm delete"}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
