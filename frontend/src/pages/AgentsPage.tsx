import { useCallback, useEffect, useState } from "react";

import { AgentFormModal } from "../components/agents/AgentFormModal";
import { DeleteAgentModal } from "../components/agents/DeleteAgentModal";
import { PageHeader } from "../components/layout/PageHeader";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { CopyButton } from "../components/ui/CopyButton";
import { DataTable } from "../components/ui/DataTable";
import type { DataTableColumn } from "../components/ui/DataTable";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { Input } from "../components/ui/Input";
import { Pagination } from "../components/ui/Pagination";
import { Select } from "../components/ui/Select";
import { StatusBadge } from "../components/ui/StatusBadge";
import { ApiError } from "../services/api";
import { agentService } from "../services/agentService";
import type { Agent, AgentSummary } from "../types/agent";
import { hasMinRole } from "../types/project";
import type { ProjectRole } from "../types/project";

const PAGE_LIMIT = 20;

export interface AgentsPageProps {
  projectId: string;
  role: ProjectRole | null;
  onManageApiKeys?: (agentId: string) => void;
}

function formatDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

export function AgentsPage({ projectId, role, onManageApiKeys }: AgentsPageProps) {
  const canCreateOrEdit = hasMinRole(role, "member");
  const canToggleStatus = hasMinRole(role, "admin");
  const canDelete = hasMinRole(role, "owner");

  const [agents, setAgents] = useState<AgentSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [searchInput, setSearchInput] = useState("");
  const [searchFilter, setSearchFilter] = useState("");
  const [frameworkFilter, setFrameworkFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");

  const [formOpen, setFormOpen] = useState(false);
  const [editingAgent, setEditingAgent] = useState<Agent | null>(null);
  const [loadingEditId, setLoadingEditId] = useState<string | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);

  const [deleteTarget, setDeleteTarget] = useState<AgentSummary | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const loadAgents = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await agentService.listAgents(projectId, {
        search: searchFilter || undefined,
        framework: frameworkFilter || undefined,
        is_active:
          statusFilter === "active" ? true : statusFilter === "inactive" ? false : undefined,
        limit: PAGE_LIMIT,
        offset,
      });
      setAgents(response.items);
      setTotal(response.total);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to load agents.");
    } finally {
      setLoading(false);
    }
  }, [projectId, searchFilter, frameworkFilter, statusFilter, offset]);

  useEffect(() => {
    void loadAgents();
  }, [loadAgents]);

  // Reset pagination when filters or project change
  useEffect(() => {
    setOffset(0);
  }, [projectId, searchFilter, frameworkFilter, statusFilter]);

  function handleSearchSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSearchFilter(searchInput.trim());
  }

  async function handleOpenEdit(summary: AgentSummary) {
    if (loadingEditId) return;
    setActionError(null);
    setLoadingEditId(summary.id);
    try {
      const detail = await agentService.getAgent(summary.id);
      setEditingAgent(detail);
      setFormOpen(true);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Unable to load agent details.");
    } finally {
      setLoadingEditId(null);
    }
  }

  async function handleToggleStatus(agent: AgentSummary) {
    if (togglingId) return;
    setActionError(null);
    setTogglingId(agent.id);
    try {
      await agentService.updateAgentStatus(agent.id, { is_active: !agent.is_active });
      await loadAgents();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Unable to update agent status.");
    } finally {
      setTogglingId(null);
    }
  }

  async function handleConfirmDelete() {
    if (!deleteTarget || deleting) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await agentService.deleteAgent(deleteTarget.id);
      setDeleteTarget(null);
      await loadAgents();
    } catch (err) {
      setDeleteError(err instanceof ApiError ? err.message : "Unable to delete agent.");
    } finally {
      setDeleting(false);
    }
  }

  const columns: DataTableColumn<AgentSummary>[] = [
    {
      key: "name",
      header: "Agent",
      render: (row) => (
        <div className="min-w-0">
          <p className="font-medium text-white">{row.name}</p>
          <div className="mt-1 flex items-center gap-2">
            <span className="truncate font-mono text-[11px] text-slate-500">{row.id}</span>
            <CopyButton value={row.id} label="Copy ID" className="px-1.5 py-0.5 text-[10px]" />
          </div>
          {row.description && (
            <p className="mt-1 truncate text-xs text-slate-400">{row.description}</p>
          )}
        </div>
      ),
    },
    {
      key: "framework",
      header: "Framework",
      render: (row) => <Badge variant="neutral">{row.framework}</Badge>,
    },
    {
      key: "status",
      header: "Status",
      render: (row) => (
        <StatusBadge status={row.is_active ? "active" : "inactive"} />
      ),
    },
    {
      key: "created_at",
      header: "Created",
      render: (row) => (
        <span className="text-xs text-slate-400" title={row.created_at}>
          {formatDate(row.created_at)}
        </span>
      ),
    },
    {
      key: "actions",
      header: "Actions",
      align: "right",
      render: (row) => (
        <div className="flex flex-wrap items-center justify-end gap-1.5">
          {onManageApiKeys && (
            <Button variant="ghost" size="sm" onClick={() => onManageApiKeys(row.id)}>
              API keys
            </Button>
          )}
          {canCreateOrEdit && (
            <Button
              variant="secondary"
              size="sm"
              loading={loadingEditId === row.id}
              onClick={() => void handleOpenEdit(row)}
            >
              Edit
            </Button>
          )}
          {canToggleStatus && (
            <Button
              variant="secondary"
              size="sm"
              loading={togglingId === row.id}
              onClick={() => void handleToggleStatus(row)}
            >
              {row.is_active ? "Deactivate" : "Activate"}
            </Button>
          )}
          {canDelete && (
            <Button
              variant="danger"
              size="sm"
              onClick={() => {
                setDeleteError(null);
                setDeleteTarget(row);
              }}
            >
              Delete
            </Button>
          )}
        </div>
      ),
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Agents"
        description="Manage registered agents, framework configuration, and ingestion status."
        badge={role ? <StatusBadge status={role} /> : undefined}
        actions={
          canCreateOrEdit ? (
            <Button
              variant="primary"
              size="sm"
              onClick={() => {
                setEditingAgent(null);
                setFormOpen(true);
              }}
            >
              Register agent
            </Button>
          ) : undefined
        }
      />

      <form
        onSubmit={handleSearchSubmit}
        className="grid gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-4 sm:grid-cols-2 lg:grid-cols-4"
      >
        <div className="sm:col-span-2">
          <Input
            id="agent-search"
            label="Search"
            type="search"
            placeholder="Search by agent name..."
            value={searchInput}
            onChange={(e) => {
              setSearchInput(e.target.value);
              if (e.target.value === "") setSearchFilter("");
            }}
          />
        </div>
        <Select
          id="agent-framework-filter"
          label="Framework"
          value={frameworkFilter}
          onChange={(e) => setFrameworkFilter(e.target.value)}
          options={[
            { value: "", label: "All frameworks" },
            { value: "langgraph", label: "LangGraph" },
            { value: "custom", label: "Custom" },
            { value: "other", label: "Other" },
          ]}
        />
        <div className="flex items-end gap-2">
          <Select
            id="agent-status-filter"
            label="Status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            options={[
              { value: "", label: "All statuses" },
              { value: "active", label: "Active" },
              { value: "inactive", label: "Inactive" },
            ]}
          />
          <Button type="submit" variant="secondary" size="md">
            Filter
          </Button>
        </div>
      </form>

      {actionError && <ErrorBanner title="Action failed" message={actionError} />}

      {error ? (
        <ErrorBanner
          title="Unable to load agents"
          message={error}
          onRetry={() => void loadAgents()}
        />
      ) : (
        <>
          <DataTable
            ariaLabel="Project agents"
            columns={columns}
            rows={agents}
            rowKey={(row) => row.id}
            loading={loading}
            emptyTitle="No agents found"
            emptyDescription={
              searchFilter || frameworkFilter || statusFilter
                ? "Try clearing or adjusting your filters."
                : canCreateOrEdit
                  ? "Register your first agent to start ingesting traces."
                  : "No agents have been registered in this project yet."
            }
            emptyAction={
              canCreateOrEdit && !searchFilter && !frameworkFilter && !statusFilter ? (
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => {
                    setEditingAgent(null);
                    setFormOpen(true);
                  }}
                >
                  Register agent
                </Button>
              ) : undefined
            }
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

      <AgentFormModal
        open={formOpen}
        onClose={() => setFormOpen(false)}
        projectId={projectId}
        agent={editingAgent}
        onSaved={() => void loadAgents()}
      />

      <DeleteAgentModal
        open={deleteTarget !== null}
        agent={deleteTarget}
        deleting={deleting}
        error={deleteError}
        onClose={() => setDeleteTarget(null)}
        onConfirm={() => void handleConfirmDelete()}
      />
    </div>
  );
}
