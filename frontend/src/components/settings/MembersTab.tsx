import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";

import { ApiError } from "../../services/api";
import { memberService } from "../../services/memberService";
import type { ProjectMember } from "../../types/member";
import { hasMinRole } from "../../types/project";
import type { ProjectRole } from "../../types/project";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import type { DataTableColumn } from "../ui/DataTable";
import { ErrorBanner } from "../ui/ErrorBanner";
import { Input } from "../ui/Input";
import { Modal } from "../ui/Modal";
import { Pagination } from "../ui/Pagination";
import { Select } from "../ui/Select";
import { StatusBadge } from "../ui/StatusBadge";

const PAGE_LIMIT = 20;

export interface MembersTabProps {
  projectId: string;
  role: ProjectRole | null;
}

export function MembersTab({ projectId, role }: MembersTabProps) {
  const canAdd = hasMinRole(role, "admin");
  const canManageRoles = hasMinRole(role, "owner");

  const [members, setMembers] = useState<ProjectMember[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [addOpen, setAddOpen] = useState(false);
  const [newEmail, setNewEmail] = useState("");
  const [newRole, setNewRole] = useState<ProjectRole>("viewer");
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);

  const [updatingUserId, setUpdatingUserId] = useState<string | null>(null);
  const [removeTarget, setRemoveTarget] = useState<ProjectMember | null>(null);
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState<string | null>(null);

  const loadMembers = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await memberService.listMembers(projectId, {
        limit: PAGE_LIMIT,
        offset,
      });
      setMembers(response.items);
      setTotal(response.total);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to load project members.");
    } finally {
      setLoading(false);
    }
  }, [projectId, offset]);

  useEffect(() => {
    void loadMembers();
  }, [loadMembers]);

  useEffect(() => {
    setOffset(0);
  }, [projectId]);

  async function handleAddMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (adding || !canAdd) return;
    setAddError(null);

    const trimmedEmail = newEmail.trim().toLowerCase();
    if (!trimmedEmail || !trimmedEmail.includes("@")) {
      setAddError("Enter a valid email address for an existing registered user.");
      return;
    }

    setAdding(true);
    try {
      await memberService.addMember(projectId, { email: trimmedEmail, role: newRole });
      setNewEmail("");
      setNewRole("viewer");
      setAddOpen(false);
      await loadMembers();
    } catch (err) {
      setAddError(err instanceof ApiError ? err.message : "Unable to add member.");
    } finally {
      setAdding(false);
    }
  }

  async function handleChangeRole(member: ProjectMember, nextRole: ProjectRole) {
    if (!canManageRoles || updatingUserId || member.role === nextRole) return;
    setActionError(null);
    setUpdatingUserId(member.user_id);
    try {
      await memberService.updateMemberRole(projectId, member.user_id, { role: nextRole });
      await loadMembers();
    } catch (err) {
      setActionError(
        err instanceof ApiError ? err.message : "Unable to update member role.",
      );
    } finally {
      setUpdatingUserId(null);
    }
  }

  async function handleConfirmRemove() {
    if (!removeTarget || removing || !canManageRoles) return;
    setRemoving(true);
    setRemoveError(null);
    try {
      await memberService.removeMember(projectId, removeTarget.user_id);
      setRemoveTarget(null);
      await loadMembers();
    } catch (err) {
      setRemoveError(err instanceof ApiError ? err.message : "Unable to remove member.");
    } finally {
      setRemoving(false);
    }
  }

  const columns: DataTableColumn<ProjectMember>[] = [
    {
      key: "member",
      header: "Member",
      render: (row) => (
        <div>
          <p className="font-medium text-white">{row.full_name || row.email}</p>
          {row.full_name && <p className="text-xs text-slate-400">{row.email}</p>}
        </div>
      ),
    },
    {
      key: "role",
      header: "Role",
      render: (row) =>
        canManageRoles ? (
          <div className="w-32">
            <select
              aria-label={`Role for ${row.email}`}
              disabled={updatingUserId === row.user_id}
              value={row.role}
              onChange={(e) => void handleChangeRole(row, e.target.value as ProjectRole)}
              className="block w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs font-medium text-white focus:border-sky-400 focus:outline-none disabled:opacity-60"
            >
              <option value="viewer">viewer</option>
              <option value="member">member</option>
              <option value="admin">admin</option>
              <option value="owner">owner</option>
            </select>
          </div>
        ) : (
          <StatusBadge status={row.role} />
        ),
    },
    {
      key: "actions",
      header: "Actions",
      align: "right",
      render: (row) =>
        canManageRoles ? (
          <Button
            variant="danger"
            size="sm"
            onClick={() => {
              setRemoveError(null);
              setRemoveTarget(row);
            }}
          >
            Remove
          </Button>
        ) : (
          <span className="text-xs text-slate-500">Owner only</span>
        ),
    },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-white">Project Members</h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Adds existing registered TrustLayer users directly. No invitation email is sent.
          </p>
        </div>
        {canAdd && (
          <Button
            variant="primary"
            size="sm"
            onClick={() => {
              setAddError(null);
              setAddOpen(true);
            }}
          >
            Add member
          </Button>
        )}
      </div>

      {actionError && <ErrorBanner title="Member update failed" message={actionError} />}

      {error ? (
        <ErrorBanner
          title="Unable to load members"
          message={error}
          onRetry={() => void loadMembers()}
        />
      ) : (
        <>
          <DataTable
            ariaLabel="Project members"
            columns={columns}
            rows={members}
            rowKey={(row) => row.id}
            loading={loading}
            emptyTitle="No members found"
            emptyDescription="Project members with access will appear here."
          />
          {!loading && total > 0 && (
            <Pagination
              total={total}
              limit={PAGE_LIMIT}
              offset={offset}
              onPageChange={setOffset}
            />
          )}
        </>
      )}

      <Modal
        open={addOpen}
        onClose={() => {
          if (!adding) setAddOpen(false);
        }}
        title="Add project member"
        description="The user must already have a registered TrustLayer AI account. No invitation email is sent."
      >
        <form onSubmit={handleAddMember} className="space-y-4">
          {addError && <ErrorBanner title="Unable to add member" message={addError} />}
          <Input
            id="member-email"
            label="Registered user email"
            type="email"
            required
            disabled={adding}
            value={newEmail}
            onChange={(e) => setNewEmail(e.target.value)}
            placeholder="teammate@example.com"
          />
          <Select
            id="member-role"
            label="Role"
            disabled={adding}
            value={newRole}
            onChange={(e) => setNewRole(e.target.value as ProjectRole)}
            options={[
              { value: "viewer", label: "Viewer (read-only)" },
              { value: "member", label: "Member (agents & evaluations)" },
              { value: "admin", label: "Admin (settings, members, API keys)" },
              { value: "owner", label: "Owner (full control)" },
            ]}
          />
          <div className="flex items-center justify-end gap-2 pt-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={adding}
              onClick={() => setAddOpen(false)}
            >
              Cancel
            </Button>
            <Button type="submit" variant="primary" size="sm" loading={adding}>
              {adding ? "Adding..." : "Add member"}
            </Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={removeTarget !== null}
        onClose={() => {
          if (!removing) setRemoveTarget(null);
        }}
        title="Remove member"
        description="The user will immediately lose access to this project."
      >
        <div className="space-y-4">
          {removeError && <ErrorBanner title="Removal failed" message={removeError} />}
          <p className="text-sm text-slate-300">
            Remove <span className="font-semibold text-white">{removeTarget?.email}</span> from
            this project?
          </p>
          <p className="text-xs text-slate-500">
            The backend prevents removing or demoting the last remaining owner.
          </p>
          <div className="flex items-center justify-end gap-2 pt-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={removing}
              onClick={() => setRemoveTarget(null)}
            >
              Cancel
            </Button>
            <Button
              variant="danger"
              size="sm"
              loading={removing}
              onClick={() => void handleConfirmRemove()}
            >
              {removing ? "Removing..." : "Remove member"}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
