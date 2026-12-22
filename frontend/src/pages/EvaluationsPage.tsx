import { useCallback, useEffect, useState } from "react";

import { DefinitionCreateModal } from "../components/evaluations/DefinitionCreateModal";
import { EvaluationRunDetailModal } from "../components/evaluations/EvaluationRunDetailModal";
import { RunEvaluationModal } from "../components/evaluations/RunEvaluationModal";
import { PageHeader } from "../components/layout/PageHeader";
import { formatTimestamp } from "../components/traces/traceFormatters";
import { Button } from "../components/ui/Button";
import { DataTable } from "../components/ui/DataTable";
import type { DataTableColumn } from "../components/ui/DataTable";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { Input } from "../components/ui/Input";
import { Pagination } from "../components/ui/Pagination";
import { Select } from "../components/ui/Select";
import { StatusBadge } from "../components/ui/StatusBadge";
import { Tabs } from "../components/ui/Tabs";
import { agentService } from "../services/agentService";
import { ApiError } from "../services/api";
import { evaluationService } from "../services/evaluationService";
import type { AgentSummary } from "../types/agent";
import type {
  EvaluationDefinitionSummary,
  EvaluationRunStatus,
  EvaluationRunSummary,
  EvaluatorCatalogItem,
} from "../types/evaluation";
import { hasMinRole } from "../types/project";
import type { ProjectRole } from "../types/project";

type EvaluationsTab = "runs" | "definitions";

const PAGE_LIMIT = 20;

export interface EvaluationsPageProps {
  projectId: string;
  role: ProjectRole | null;
}

export function EvaluationsPage({ projectId, role }: EvaluationsPageProps) {
  const canRunEvaluation = hasMinRole(role, "member");
  const canManageDefinitions = hasMinRole(role, "admin");

  const [activeTab, setActiveTab] = useState<EvaluationsTab>("runs");
  const [agents, setAgents] = useState<AgentSummary[]>([]);
  const [catalog, setCatalog] = useState<EvaluatorCatalogItem[]>([]);
  const [catalogError, setCatalogError] = useState<string | null>(null);

  // Evaluation Runs state
  const [runs, setRuns] = useState<EvaluationRunSummary[]>([]);
  const [runsTotal, setRunsTotal] = useState(0);
  const [runsOffset, setRunsOffset] = useState(0);
  const [loadingRuns, setLoadingRuns] = useState(true);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [runTraceFilter, setRunTraceFilter] = useState("");
  const [runAgentFilter, setRunAgentFilter] = useState("");
  const [runStatusFilter, setRunStatusFilter] = useState<"" | EvaluationRunStatus>("");
  const [runMetricFilter, setRunMetricFilter] = useState("");
  const [runFromFilter, setRunFromFilter] = useState("");
  const [runToFilter, setRunToFilter] = useState("");

  // Definitions state
  const [definitions, setDefinitions] = useState<EvaluationDefinitionSummary[]>([]);
  const [defsTotal, setDefsTotal] = useState(0);
  const [defsOffset, setDefsOffset] = useState(0);
  const [loadingDefs, setLoadingDefs] = useState(true);
  const [defsError, setDefsError] = useState<string | null>(null);
  const [defAgentFilter, setDefAgentFilter] = useState("");
  const [defStatusFilter, setDefStatusFilter] = useState("");
  const [togglingDefId, setTogglingDefId] = useState<string | null>(null);
  const [defActionError, setDefActionError] = useState<string | null>(null);

  // Modals
  const [createDefOpen, setCreateDefOpen] = useState(false);
  const [runModalOpen, setRunModalOpen] = useState(false);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const res = await agentService.listAgents(projectId, { limit: 100, offset: 0 });
        if (active) setAgents(res.items);
      } catch {
        if (active) setAgents([]);
      }
    })();
    return () => {
      active = false;
    };
  }, [projectId]);

  useEffect(() => {
    let active = true;
    setCatalogError(null);
    void (async () => {
      try {
        const res = await evaluationService.listEvaluators();
        if (active) setCatalog(res.items);
      } catch (err) {
        if (active) {
          setCatalogError(
            err instanceof ApiError ? err.message : "Unable to load evaluator catalog.",
          );
        }
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const loadRuns = useCallback(async () => {
    setLoadingRuns(true);
    setRunsError(null);
    try {
      const response = await evaluationService.listRuns({
        project_id: projectId,
        trace_id: runTraceFilter.trim() || undefined,
        agent_id: runAgentFilter || undefined,
        status: runStatusFilter || undefined,
        metric_name: runMetricFilter.trim() || undefined,
        created_from: runFromFilter ? new Date(runFromFilter).toISOString() : undefined,
        created_to: runToFilter ? new Date(runToFilter).toISOString() : undefined,
        sort_order: "desc",
        limit: PAGE_LIMIT,
        offset: runsOffset,
      });
      setRuns(response.items);
      setRunsTotal(response.total);
    } catch (err) {
      setRunsError(err instanceof ApiError ? err.message : "Unable to load evaluation runs.");
    } finally {
      setLoadingRuns(false);
    }
  }, [
    projectId,
    runTraceFilter,
    runAgentFilter,
    runStatusFilter,
    runMetricFilter,
    runFromFilter,
    runToFilter,
    runsOffset,
  ]);

  const loadDefinitions = useCallback(async () => {
    setLoadingDefs(true);
    setDefsError(null);
    try {
      const response = await evaluationService.listDefinitions(projectId, {
        agent_id: defAgentFilter || undefined,
        is_active:
          defStatusFilter === "active"
            ? true
            : defStatusFilter === "inactive"
              ? false
              : undefined,
        limit: PAGE_LIMIT,
        offset: defsOffset,
      });
      setDefinitions(response.items);
      setDefsTotal(response.total);
    } catch (err) {
      setDefsError(err instanceof ApiError ? err.message : "Unable to load definitions.");
    } finally {
      setLoadingDefs(false);
    }
  }, [projectId, defAgentFilter, defStatusFilter, defsOffset]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  useEffect(() => {
    void loadDefinitions();
  }, [loadDefinitions]);

  useEffect(() => {
    setRunsOffset(0);
  }, [
    projectId,
    runTraceFilter,
    runAgentFilter,
    runStatusFilter,
    runMetricFilter,
    runFromFilter,
    runToFilter,
  ]);

  useEffect(() => {
    setDefsOffset(0);
  }, [projectId, defAgentFilter, defStatusFilter]);

  async function handleToggleDefinitionStatus(def: EvaluationDefinitionSummary) {
    if (!canManageDefinitions || togglingDefId) return;
    setDefActionError(null);
    setTogglingDefId(def.id);
    try {
      await evaluationService.updateDefinitionStatus(def.id, { is_active: !def.is_active });
      await loadDefinitions();
    } catch (err) {
      setDefActionError(
        err instanceof ApiError ? err.message : "Unable to update definition status.",
      );
    } finally {
      setTogglingDefId(null);
    }
  }

  const runColumns: DataTableColumn<EvaluationRunSummary>[] = [
    {
      key: "id",
      header: "Run ID",
      render: (row) => (
        <span className="font-mono text-xs font-medium text-sky-300">{row.id}</span>
      ),
    },
    {
      key: "trace_id",
      header: "Trace",
      render: (row) => (
        <span className="font-mono text-xs text-slate-300">{row.trace_id}</span>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (row) => <StatusBadge status={row.status} className="text-[10px]" />,
    },
    {
      key: "overall_score",
      header: "Overall Score",
      align: "right",
      render: (row) => (
        <span className="font-mono text-xs font-semibold text-white">
          {row.overall_score ?? "—"}
        </span>
      ),
    },
    {
      key: "result_count",
      header: "Criteria",
      align: "right",
      render: (row) => <span className="font-mono text-xs">{row.result_count}</span>,
    },
    {
      key: "created_at",
      header: "Created",
      render: (row) => (
        <span className="text-xs text-slate-400">{formatTimestamp(row.created_at)}</span>
      ),
    },
  ];

  const defColumns: DataTableColumn<EvaluationDefinitionSummary>[] = [
    {
      key: "name",
      header: "Definition",
      render: (row) => (
        <div>
          <p className="font-medium text-white">{row.name}</p>
          <p className="font-mono text-[11px] text-slate-400">v{row.version}</p>
          {row.description && (
            <p className="mt-0.5 text-xs text-slate-400">{row.description}</p>
          )}
        </div>
      ),
    },
    {
      key: "criterion_count",
      header: "Criteria",
      align: "right",
      render: (row) => <span className="font-mono text-xs">{row.criterion_count}</span>,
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
        <span className="text-xs text-slate-400">{formatTimestamp(row.created_at)}</span>
      ),
    },
    {
      key: "actions",
      header: "Actions",
      align: "right",
      render: (row) =>
        canManageDefinitions ? (
          <Button
            variant="secondary"
            size="sm"
            loading={togglingDefId === row.id}
            onClick={() => void handleToggleDefinitionStatus(row)}
          >
            {row.is_active ? "Deactivate" : "Activate"}
          </Button>
        ) : (
          <span className="text-xs text-slate-500">Admin only</span>
        ),
    },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        title="Evaluations"
        description="Manage immutable evaluation definitions, execute evaluations synchronously, and inspect criterion results."
        badge={role ? <StatusBadge status={role} /> : undefined}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {canRunEvaluation && (
              <Button variant="primary" size="sm" onClick={() => setRunModalOpen(true)}>
                Run evaluation
              </Button>
            )}
            {canManageDefinitions && (
              <Button
                variant="secondary"
                size="sm"
                disabled={catalog.length === 0}
                onClick={() => setCreateDefOpen(true)}
              >
                New definition
              </Button>
            )}
          </div>
        }
      />

      {catalogError && (
        <ErrorBanner title="Evaluator catalog unavailable" message={catalogError} />
      )}

      <Tabs<EvaluationsTab>
        ariaLabel="Evaluation sections"
        activeId={activeTab}
        onChange={setActiveTab}
        items={[
          { id: "runs", label: "Evaluation Runs", count: runsTotal },
          { id: "definitions", label: "Definitions", count: defsTotal },
        ]}
      >
        {activeTab === "runs" && (
          <div className="space-y-4">
            <div className="grid gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-4 sm:grid-cols-2 lg:grid-cols-3">
              <Input
                id="eval-run-trace-filter"
                label="Trace ID"
                placeholder="UUID..."
                value={runTraceFilter}
                onChange={(e) => setRunTraceFilter(e.target.value)}
              />
              <Select
                id="eval-run-agent-filter"
                label="Agent"
                value={runAgentFilter}
                onChange={(e) => setRunAgentFilter(e.target.value)}
                options={[
                  { value: "", label: "All agents" },
                  ...agents.map((a) => ({ value: a.id, label: a.name })),
                ]}
              />
              <Select
                id="eval-run-status-filter"
                label="Status"
                value={runStatusFilter}
                onChange={(e) => setRunStatusFilter(e.target.value as "" | EvaluationRunStatus)}
                options={[
                  { value: "", label: "All statuses" },
                  { value: "completed", label: "Completed" },
                  { value: "running", label: "Running" },
                  { value: "pending", label: "Pending" },
                  { value: "failed", label: "Failed" },
                ]}
              />
              <Input
                id="eval-run-metric-filter"
                label="Metric name"
                placeholder="Exact metric name..."
                value={runMetricFilter}
                onChange={(e) => setRunMetricFilter(e.target.value)}
              />
              <Input
                id="eval-run-from-filter"
                label="Created from"
                type="datetime-local"
                value={runFromFilter}
                onChange={(e) => setRunFromFilter(e.target.value)}
              />
              <div className="flex items-end gap-2">
                <Input
                  id="eval-run-to-filter"
                  label="Created to"
                  type="datetime-local"
                  value={runToFilter}
                  onChange={(e) => setRunToFilter(e.target.value)}
                />
                <Button
                  variant="secondary"
                  size="md"
                  loading={loadingRuns}
                  onClick={() => void loadRuns()}
                >
                  Refresh
                </Button>
              </div>
            </div>

            {runsError ? (
              <ErrorBanner
                title="Unable to load evaluation runs"
                message={runsError}
                onRetry={() => void loadRuns()}
              />
            ) : (
              <>
                <DataTable
                  ariaLabel="Evaluation runs"
                  columns={runColumns}
                  rows={runs}
                  rowKey={(row) => row.id}
                  loading={loadingRuns}
                  onRowClick={(row) => setSelectedRunId(row.id)}
                  emptyTitle="No evaluation runs found"
                  emptyDescription="Run an active definition against a trace to see evaluation outcomes here."
                />
                {!loadingRuns && runsTotal > 0 && (
                  <Pagination
                    total={runsTotal}
                    limit={PAGE_LIMIT}
                    offset={runsOffset}
                    onPageChange={setRunsOffset}
                  />
                )}
              </>
            )}
          </div>
        )}

        {activeTab === "definitions" && (
          <div className="space-y-4">
            <div className="grid gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-4 sm:grid-cols-2 lg:grid-cols-3">
              <Select
                id="def-agent-filter"
                label="Agent"
                value={defAgentFilter}
                onChange={(e) => setDefAgentFilter(e.target.value)}
                options={[
                  { value: "", label: "All agents" },
                  ...agents.map((a) => ({ value: a.id, label: a.name })),
                ]}
              />
              <Select
                id="def-status-filter"
                label="Status"
                value={defStatusFilter}
                onChange={(e) => setDefStatusFilter(e.target.value)}
                options={[
                  { value: "", label: "All statuses" },
                  { value: "active", label: "Active" },
                  { value: "inactive", label: "Inactive" },
                ]}
              />
              <div className="flex items-end">
                <Button
                  variant="secondary"
                  size="md"
                  loading={loadingDefs}
                  onClick={() => void loadDefinitions()}
                >
                  Refresh
                </Button>
              </div>
            </div>

            {defActionError && (
              <ErrorBanner title="Status update failed" message={defActionError} />
            )}

            {defsError ? (
              <ErrorBanner
                title="Unable to load evaluation definitions"
                message={defsError}
                onRetry={() => void loadDefinitions()}
              />
            ) : (
              <>
                <DataTable
                  ariaLabel="Evaluation definitions"
                  columns={defColumns}
                  rows={definitions}
                  rowKey={(row) => row.id}
                  loading={loadingDefs}
                  emptyTitle="No evaluation definitions found"
                  emptyDescription={
                    canManageDefinitions
                      ? "Create an immutable evaluation definition using built-in evaluators."
                      : "No evaluation definitions exist for this project yet."
                  }
                />
                {!loadingDefs && defsTotal > 0 && (
                  <Pagination
                    total={defsTotal}
                    limit={PAGE_LIMIT}
                    offset={defsOffset}
                    onPageChange={setDefsOffset}
                  />
                )}
              </>
            )}
          </div>
        )}
      </Tabs>

      <DefinitionCreateModal
        open={createDefOpen}
        projectId={projectId}
        agents={agents}
        catalog={catalog}
        onClose={() => setCreateDefOpen(false)}
        onCreated={() => void loadDefinitions()}
      />

      <RunEvaluationModal
        open={runModalOpen}
        projectId={projectId}
        onClose={() => setRunModalOpen(false)}
        onCompleted={(run) => {
          setSelectedRunId(run.id);
          void loadRuns();
        }}
      />

      <EvaluationRunDetailModal
        runId={selectedRunId}
        onClose={() => setSelectedRunId(null)}
      />
    </div>
  );
}
