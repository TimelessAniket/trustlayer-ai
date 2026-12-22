import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { PageHeader } from "../components/layout/PageHeader";
import { formatLatency, formatTimestamp } from "../components/traces/traceFormatters";
import { Button } from "../components/ui/Button";
import { DataTable } from "../components/ui/DataTable";
import type { DataTableColumn } from "../components/ui/DataTable";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { Input } from "../components/ui/Input";
import { Pagination } from "../components/ui/Pagination";
import { Select } from "../components/ui/Select";
import { StatusBadge } from "../components/ui/StatusBadge";
import { traceDetailPath } from "../lib/router";
import { agentService } from "../services/agentService";
import { ApiError, isAbortError } from "../services/api";
import { traceService } from "../services/traceService";
import type { AgentSummary } from "../types/agent";
import type { SortOrder, TraceSortBy, TraceStatus, TraceSummary } from "../types/trace";

const PAGE_LIMIT = 20;

export interface TraceExplorerPageProps {
  projectId: string;
  onNavigate: (to: string) => void;
}

export function TraceExplorerPage({ projectId, onNavigate }: TraceExplorerPageProps) {
  const [agents, setAgents] = useState<AgentSummary[]>([]);
  const [traces, setTraces] = useState<TraceSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [agentFilter, setAgentFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<"" | TraceStatus>("");
  const [startFrom, setStartFrom] = useState("");
  const [startTo, setStartTo] = useState("");
  const [sortBy, setSortBy] = useState<TraceSortBy>("start_time");
  const [sortOrder, setSortOrder] = useState<SortOrder>("desc");
  const abortRef = useRef<AbortController | null>(null);
  const requestIdRef = useRef(0);

  const agentNameById = useMemo(() => {
    const map = new Map<string, string>();
    for (const agent of agents) {
      map.set(agent.id, agent.name);
    }
    return map;
  }, [agents]);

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

  const loadTraces = useCallback(async () => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const reqId = ++requestIdRef.current;

    setLoading(true);
    setError(null);
    try {
      const fromIso = startFrom ? new Date(startFrom).toISOString() : undefined;
      const toIso = startTo ? new Date(startTo).toISOString() : undefined;
      const response = await traceService.listTraces(
        {
          project_id: projectId,
          agent_id: agentFilter || undefined,
          status: statusFilter || undefined,
          start_from: fromIso,
          start_to: toIso,
          sort_by: sortBy,
          sort_order: sortOrder,
          limit: PAGE_LIMIT,
          offset,
        },
        controller.signal,
      );
      if (controller.signal.aborted || reqId !== requestIdRef.current) return;
      setTraces(response.items);
      setTotal(response.total);
    } catch (err) {
      if (isAbortError(err) || controller.signal.aborted || reqId !== requestIdRef.current) {
        return;
      }
      setError(err instanceof ApiError ? err.message : "Unable to load traces.");
    } finally {
      if (reqId === requestIdRef.current && !controller.signal.aborted) {
        setLoading(false);
      }
    }
  }, [projectId, agentFilter, statusFilter, startFrom, startTo, sortBy, sortOrder, offset]);

  useEffect(() => {
    void loadTraces();
    return () => {
      abortRef.current?.abort();
    };
  }, [loadTraces]);

  useEffect(() => {
    setOffset(0);
  }, [projectId, agentFilter, statusFilter, startFrom, startTo, sortBy, sortOrder]);

  function clearFilters() {
    setAgentFilter("");
    setStatusFilter("");
    setStartFrom("");
    setStartTo("");
    setSortBy("start_time");
    setSortOrder("desc");
    setOffset(0);
  }

  const columns: DataTableColumn<TraceSummary>[] = [
    {
      key: "id",
      header: "Trace",
      render: (row) => (
        <div className="min-w-0">
          <p className="truncate font-mono text-xs font-medium text-sky-300">{row.id}</p>
          {row.external_trace_id && (
            <p className="truncate font-mono text-[11px] text-slate-400">
              ext: {row.external_trace_id}
            </p>
          )}
          {row.error_message && (
            <p className="mt-1 max-w-xs truncate text-xs text-rose-300" title={row.error_message}>
              {row.error_message}
            </p>
          )}
        </div>
      ),
    },
    {
      key: "agent",
      header: "Agent",
      render: (row) => (
        <span className="text-xs text-slate-200">
          {agentNameById.get(row.agent_id) ?? row.agent_id}
        </span>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (row) => <StatusBadge status={row.status} className="text-[10px]" />,
    },
    {
      key: "start_time",
      header: "Started",
      render: (row) => (
        <span className="text-xs text-slate-400" title={row.start_time}>
          {formatTimestamp(row.start_time)}
        </span>
      ),
    },
    {
      key: "end_time",
      header: "Completed",
      render: (row) => (
        <span className="text-xs text-slate-400" title={row.end_time ?? undefined}>
          {formatTimestamp(row.end_time)}
        </span>
      ),
    },
    {
      key: "total_latency_ms",
      header: "Latency",
      align: "right",
      render: (row) => (
        <span className="font-mono text-xs text-slate-200">
          {formatLatency(row.total_latency_ms)}
        </span>
      ),
    },
  ];

  const hasFilters = Boolean(agentFilter || statusFilter || startFrom || startTo);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Traces"
        description="Paginated execution history for agents in this project."
        actions={
          <div className="flex items-center gap-2">
            {hasFilters && (
              <Button variant="ghost" size="sm" onClick={clearFilters}>
                Clear filters
              </Button>
            )}
            <Button variant="secondary" size="sm" loading={loading} onClick={() => void loadTraces()}>
              Refresh
            </Button>
          </div>
        }
      />

      <div className="grid gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-4 sm:grid-cols-2 lg:grid-cols-3">
        <Select
          id="trace-agent-filter"
          label="Agent"
          value={agentFilter}
          onChange={(e) => setAgentFilter(e.target.value)}
          options={[
            { value: "", label: "All agents" },
            ...agents.map((a) => ({ value: a.id, label: a.name })),
          ]}
        />

        <Select
          id="trace-status-filter"
          label="Status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as "" | TraceStatus)}
          options={[
            { value: "", label: "All statuses" },
            { value: "completed", label: "Completed" },
            { value: "running", label: "Running" },
            { value: "failed", label: "Failed" },
          ]}
        />

        <div className="grid grid-cols-2 gap-2">
          <Select
            id="trace-sort-by"
            label="Sort by"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as TraceSortBy)}
            options={[
              { value: "start_time", label: "Start time" },
              { value: "created_at", label: "Created at" },
            ]}
          />
          <Select
            id="trace-sort-order"
            label="Order"
            value={sortOrder}
            onChange={(e) => setSortOrder(e.target.value as SortOrder)}
            options={[
              { value: "desc", label: "Newest" },
              { value: "asc", label: "Oldest" },
            ]}
          />
        </div>

        <Input
          id="trace-start-from"
          label="Start from (optional)"
          type="datetime-local"
          value={startFrom}
          onChange={(e) => setStartFrom(e.target.value)}
        />

        <Input
          id="trace-start-to"
          label="Start to (optional)"
          type="datetime-local"
          value={startTo}
          onChange={(e) => setStartTo(e.target.value)}
        />
      </div>

      {error ? (
        <ErrorBanner
          title="Unable to load traces"
          message={error}
          onRetry={() => void loadTraces()}
        />
      ) : (
        <>
          <DataTable
            ariaLabel="Project traces"
            columns={columns}
            rows={traces}
            rowKey={(row) => row.id}
            loading={loading}
            onRowClick={(row) => onNavigate(traceDetailPath(projectId, row.id))}
            emptyTitle="No traces found"
            emptyDescription={
              hasFilters
                ? "Try clearing or adjusting the active filters."
                : "Submit execution traces using a scoped agent API key to inspect them here."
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
    </div>
  );
}
