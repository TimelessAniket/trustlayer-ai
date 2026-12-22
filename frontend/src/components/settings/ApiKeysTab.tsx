import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";

import { ApiError } from "../../services/api";
import { agentService } from "../../services/agentService";
import { apiKeyService } from "../../services/apiKeyService";
import type { AgentSummary } from "../../types/agent";
import type { AgentAPIKey } from "../../types/apiKey";
import { hasMinRole } from "../../types/project";
import type { ProjectRole } from "../../types/project";
import { Button } from "../ui/Button";
import { CopyButton } from "../ui/CopyButton";
import { DataTable } from "../ui/DataTable";
import type { DataTableColumn } from "../ui/DataTable";
import { EmptyState } from "../ui/EmptyState";
import { ErrorBanner } from "../ui/ErrorBanner";
import { Input } from "../ui/Input";
import { Modal } from "../ui/Modal";
import { Pagination } from "../ui/Pagination";
import { Select } from "../ui/Select";
import { StatusBadge } from "../ui/StatusBadge";

const PAGE_LIMIT = 20;

export interface ApiKeysTabProps {
  projectId: string;
  role: ProjectRole | null;
  initialAgentId?: string;
}

function formatDate(iso: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function keyStatus(row: AgentAPIKey): "revoked" | "inactive" | "active" {
  if (row.revoked_at) return "revoked";
  if (row.expires_at && new Date(row.expires_at).getTime() <= Date.now()) return "inactive";
  return "active";
}

export function ApiKeysTab({ projectId, role, initialAgentId }: ApiKeysTabProps) {
  const canManageKeys = hasMinRole(role, "admin");

  const [agents, setAgents] = useState<AgentSummary[]>([]);
  const [selectedAgentId, setSelectedAgentId] = useState<string>(initialAgentId ?? "");
  const [loadingAgents, setLoadingAgents] = useState(true);
  const [agentsError, setAgentsError] = useState<string | null>(null);

  const [keys, setKeys] = useState<AgentAPIKey[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loadingKeys, setLoadingKeys] = useState(false);
  const [keysError, setKeysError] = useState<string | null>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [keyName, setKeyName] = useState("");
  const [expiresAt, setExpiresAt] = useState("");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Plaintext secret is held strictly in transient React state and cleared on modal close.
  const [oneTimeSecret, setOneTimeSecret] = useState<string | null>(null);
  const [oneTimeKeyName, setOneTimeKeyName] = useState<string>("");

  const [revokeTarget, setRevokeTarget] = useState<AgentAPIKey | null>(null);
  const [revoking, setRevoking] = useState(false);
  const [revokeError, setRevokeError] = useState<string | null>(null);

  const loadAgents = useCallback(async () => {
    setLoadingAgents(true);
    setAgentsError(null);
    try {
      const response = await agentService.listAgents(projectId, { limit: 100, offset: 0 });
      setAgents(response.items);
      setSelectedAgentId((prev) => {
        if (initialAgentId && response.items.some((a) => a.id === initialAgentId)) {
          return initialAgentId;
        }
        if (prev && response.items.some((a) => a.id === prev)) return prev;
        return response.items[0]?.id ?? "";
      });
    } catch (err) {
      setAgentsError(err instanceof ApiError ? err.message : "Unable to load agents.");
    } finally {
      setLoadingAgents(false);
    }
  }, [projectId, initialAgentId]);

  useEffect(() => {
    void loadAgents();
  }, [loadAgents]);

  const loadKeys = useCallback(async () => {
    if (!selectedAgentId) {
      setKeys([]);
      setTotal(0);
      return;
    }
    setLoadingKeys(true);
    setKeysError(null);
    try {
      const response = await apiKeyService.listKeys(projectId, selectedAgentId, {
        limit: PAGE_LIMIT,
        offset,
      });
      setKeys(response.items);
      setTotal(response.total);
    } catch (err) {
      setKeysError(err instanceof ApiError ? err.message : "Unable to load API keys.");
    } finally {
      setLoadingKeys(false);
    }
  }, [projectId, selectedAgentId, offset]);

  useEffect(() => {
    void loadKeys();
  }, [loadKeys]);

  useEffect(() => {
    setOffset(0);
  }, [projectId, selectedAgentId]);

  // Ensure any transient plaintext secret is cleared if the component unmounts.
  useEffect(() => {
    return () => {
      setOneTimeSecret(null);
      setOneTimeKeyName("");
    };
  }, []);

  function closeSecretModal() {
    setOneTimeSecret(null);
    setOneTimeKeyName("");
  }

  async function handleCreateKey(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedAgentId || creating || !canManageKeys) return;
    setCreateError(null);

    const trimmedName = keyName.trim();
    if (!trimmedName) {
      setCreateError("API key name is required.");
      return;
    }

    let isoExpiry: string | null = null;
    if (expiresAt.trim()) {
      const parsed = new Date(expiresAt);
      if (Number.isNaN(parsed.getTime())) {
        setCreateError("Expiration must be a valid date/time.");
        return;
      }
      isoExpiry = parsed.toISOString();
    }

    setCreating(true);
    try {
      const created = await apiKeyService.createKey(projectId, selectedAgentId, {
        name: trimmedName,
        expires_at: isoExpiry,
      });
      setKeyName("");
      setExpiresAt("");
      setCreateOpen(false);
      setOneTimeKeyName(created.name);
      setOneTimeSecret(created.api_key);
      await loadKeys();
    } catch (err) {
      setCreateError(err instanceof ApiError ? err.message : "Unable to create API key.");
    } finally {
      setCreating(false);
    }
  }

  async function handleConfirmRevoke() {
    if (!revokeTarget || !selectedAgentId || revoking || !canManageKeys) return;
    setRevoking(true);
    setRevokeError(null);
    try {
      await apiKeyService.revokeKey(projectId, selectedAgentId, revokeTarget.id);
      setRevokeTarget(null);
      await loadKeys();
    } catch (err) {
      setRevokeError(err instanceof ApiError ? err.message : "Unable to revoke API key.");
    } finally {
      setRevoking(false);
    }
  }

  const columns: DataTableColumn<AgentAPIKey>[] = [
    {
      key: "name",
      header: "Key Name",
      render: (row) => (
        <div>
          <p className="font-medium text-white">{row.name}</p>
          <p className="font-mono text-xs text-slate-400">{row.key_prefix}••••••••</p>
        </div>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (row) => {
        const status = keyStatus(row);
        const label =
          status === "revoked" ? "revoked" : status === "inactive" ? "expired" : "active";
        return <StatusBadge status={status} label={label} />;
      },
    },
    {
      key: "created_at",
      header: "Created",
      render: (row) => (
        <span className="text-xs text-slate-400">{formatDate(row.created_at)}</span>
      ),
    },
    {
      key: "last_used_at",
      header: "Last Used",
      render: (row) => (
        <span className="text-xs text-slate-400">{formatDate(row.last_used_at)}</span>
      ),
    },
    {
      key: "expires_at",
      header: "Expires",
      render: (row) => (
        <span className="text-xs text-slate-400">
          {row.expires_at ? formatDate(row.expires_at) : "Never"}
        </span>
      ),
    },
    {
      key: "actions",
      header: "Actions",
      align: "right",
      render: (row) =>
        canManageKeys && !row.revoked_at ? (
          <Button
            variant="danger"
            size="sm"
            onClick={() => {
              setRevokeError(null);
              setRevokeTarget(row);
            }}
          >
            Revoke
          </Button>
        ) : (
          <span className="text-xs text-slate-500">
            {row.revoked_at ? "Revoked" : "Admin only"}
          </span>
        ),
    },
  ];

  if (agentsError) {
    return (
      <ErrorBanner
        title="Unable to load agents"
        message={agentsError}
        onRetry={() => void loadAgents()}
      />
    );
  }

  if (!loadingAgents && agents.length === 0) {
    return (
      <EmptyState
        title="No agents registered"
        description="Register an agent in the Agents section before creating scoped ingestion API keys."
      />
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="w-full max-w-sm">
          <Select
            id="api-keys-agent-selector"
            label="Agent"
            disabled={loadingAgents || agents.length === 0}
            value={selectedAgentId}
            onChange={(e) => setSelectedAgentId(e.target.value)}
            options={agents.map((agent) => ({
              value: agent.id,
              label: `${agent.name} (${agent.framework})`,
            }))}
          />
        </div>
        {canManageKeys && selectedAgentId && (
          <Button
            variant="primary"
            size="sm"
            onClick={() => {
              setCreateError(null);
              setCreateOpen(true);
            }}
          >
            Create API key
          </Button>
        )}
      </div>

      {keysError ? (
        <ErrorBanner
          title="Unable to load API keys"
          message={keysError}
          onRetry={() => void loadKeys()}
        />
      ) : (
        <>
          <DataTable
            ariaLabel="Agent API keys"
            columns={columns}
            rows={keys}
            rowKey={(row) => row.id}
            loading={loadingKeys}
            emptyTitle="No API keys for this agent"
            emptyDescription={
              canManageKeys
                ? "Create a scoped API key so your agent can submit traces via X-API-Key."
                : "No API keys have been created for this agent yet."
            }
          />
          {!loadingKeys && total > 0 && (
            <Pagination
              total={total}
              limit={PAGE_LIMIT}
              offset={offset}
              onPageChange={setOffset}
            />
          )}
        </>
      )}

      {/* Create Key Modal */}
      <Modal
        open={createOpen}
        onClose={() => {
          if (!creating) setCreateOpen(false);
        }}
        title="Create scoped agent API key"
        description="This key can only ingest traces for the selected project and agent."
      >
        <form onSubmit={handleCreateKey} className="space-y-4">
          {createError && <ErrorBanner title="Creation failed" message={createError} />}
          <Input
            id="api-key-name"
            label="Key name"
            type="text"
            required
            maxLength={128}
            disabled={creating}
            value={keyName}
            onChange={(e) => setKeyName(e.target.value)}
            placeholder="production-langgraph-runner"
          />
          <Input
            id="api-key-expires-at"
            label="Expiration (optional)"
            type="datetime-local"
            disabled={creating}
            value={expiresAt}
            onChange={(e) => setExpiresAt(e.target.value)}
            hint="Converted to UTC ISO 8601 when submitted."
          />
          <div className="flex items-center justify-end gap-2 pt-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={creating}
              onClick={() => setCreateOpen(false)}
            >
              Cancel
            </Button>
            <Button type="submit" variant="primary" size="sm" loading={creating}>
              {creating ? "Creating..." : "Create key"}
            </Button>
          </div>
        </form>
      </Modal>

      {/* One-time Secret Display Modal */}
      <Modal
        open={oneTimeSecret !== null}
        onClose={closeSecretModal}
        title="Save your API key now"
        description={
          oneTimeKeyName
            ? `Key "${oneTimeKeyName}" was created.`
            : "Your new API key was created."
        }
      >
        <div className="space-y-4">
          <div
            role="alert"
            className="rounded-xl border border-amber-500/40 bg-amber-950/40 px-4 py-3 text-xs text-amber-200"
          >
            This plaintext API key is shown only once and cannot be retrieved again after you
            close this dialog. Store it in a secure secrets manager.
          </div>

          <div className="flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-950 p-3">
            <code className="min-w-0 flex-1 break-all font-mono text-xs text-sky-300">
              {oneTimeSecret}
            </code>
            {oneTimeSecret && <CopyButton value={oneTimeSecret} label="Copy key" />}
          </div>

          <div className="flex justify-end pt-2">
            <Button variant="primary" size="sm" onClick={closeSecretModal}>
              I have saved this key
            </Button>
          </div>
        </div>
      </Modal>

      {/* Revoke Confirmation Modal */}
      <Modal
        open={revokeTarget !== null}
        onClose={() => {
          if (!revoking) setRevokeTarget(null);
        }}
        title="Revoke API key"
        description="Agents using this key will immediately fail trace ingestion."
      >
        <div className="space-y-4">
          {revokeError && <ErrorBanner title="Revocation failed" message={revokeError} />}
          <p className="text-sm text-slate-300">
            Revoke <span className="font-semibold text-white">{revokeTarget?.name}</span> (
            <span className="font-mono text-xs text-slate-400">{revokeTarget?.key_prefix}</span>
            )?
          </p>
          <div className="flex items-center justify-end gap-2 pt-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={revoking}
              onClick={() => setRevokeTarget(null)}
            >
              Cancel
            </Button>
            <Button
              variant="danger"
              size="sm"
              loading={revoking}
              onClick={() => void handleConfirmRevoke()}
            >
              {revoking ? "Revoking..." : "Revoke key"}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
