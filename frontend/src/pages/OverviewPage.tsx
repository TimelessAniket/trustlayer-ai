import { useCallback, useEffect, useRef, useState } from "react";

import { EvaluationScoreChart } from "../components/charts/EvaluationScoreChart";
import { LatencyChart } from "../components/charts/LatencyChart";
import { TokenUsageChart } from "../components/charts/TokenUsageChart";
import { TraceVolumeChart } from "../components/charts/TraceVolumeChart";
import { PageHeader } from "../components/layout/PageHeader";
import {
  formatLatency,
  formatNullableCost,
  formatTimestamp,
} from "../components/traces/traceFormatters";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { DataTable } from "../components/ui/DataTable";
import type { DataTableColumn } from "../components/ui/DataTable";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { MetricCard } from "../components/ui/MetricCard";
import { Select } from "../components/ui/Select";
import { StatusBadge } from "../components/ui/StatusBadge";
import { projectSectionPath } from "../lib/router";
import { analyticsService } from "../services/analyticsService";
import { ApiError, isAbortError } from "../services/api";
import type {
  AgentMetricsItem,
  AnalyticsBucket,
  ProjectAgentsMetrics,
  ProjectAnalyticsSummary,
  ProjectAnalyticsTrends,
} from "../types/analytics";
import { hasMinRole } from "../types/project";
import type { Project, ProjectRole } from "../types/project";

type DateRangeKey = "24h" | "7d" | "30d" | "all";

export interface OverviewPageProps {
  project: Project;
  role: ProjectRole | null;
  onNavigate: (to: string) => void;
  onCreateProject: () => void;
}

function formatRate(value: string | null | undefined): string {
  if (value === null || value === undefined || value.trim() === "") return "—";
  const num = Number(value);
  if (!Number.isFinite(num)) return value;
  return `${(num * 100).toFixed(1)}%`;
}

function formatLatencyNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return formatLatency(Math.round(value));
}

function computeDateWindow(range: DateRangeKey): {
  start_from?: string;
  start_to?: string;
  bucket: AnalyticsBucket;
} {
  if (range === "all") return { bucket: "day" };
  const now = new Date();
  const hours = range === "24h" ? 24 : range === "7d" ? 24 * 7 : 24 * 30;
  const start = new Date(now.getTime() - hours * 60 * 60 * 1000);
  return {
    start_from: start.toISOString(),
    start_to: now.toISOString(),
    bucket: range === "24h" ? "hour" : "day",
  };
}

export function OverviewPage({
  project,
  role,
  onNavigate,
  onCreateProject,
}: OverviewPageProps) {
  const [dateRange, setDateRange] = useState<DateRangeKey>("7d");
  const [analyticsAgentId, setAnalyticsAgentId] = useState<string>("");
  const [summary, setSummary] = useState<ProjectAnalyticsSummary | null>(null);
  const [trends, setTrends] = useState<ProjectAnalyticsTrends | null>(null);
  const [agentsMetrics, setAgentsMetrics] = useState<ProjectAgentsMetrics | null>(null);
  const [loadingAnalytics, setLoadingAnalytics] = useState<boolean>(true);
  const [analyticsError, setAnalyticsError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const requestIdRef = useRef(0);

  useEffect(() => {
    setAnalyticsAgentId("");
  }, [project.id]);

  const loadAnalytics = useCallback(async () => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const reqId = ++requestIdRef.current;

    setLoadingAnalytics(true);
    setAnalyticsError(null);

    const { start_from, start_to, bucket } = computeDateWindow(dateRange);
    const agentParam = analyticsAgentId || undefined;

    try {
      const [sumRes, trendRes, agentRes] = await Promise.all([
        analyticsService.getSummary(
          project.id,
          { agent_id: agentParam, start_from, start_to },
          controller.signal,
        ),
        analyticsService.getTrends(
          project.id,
          { bucket, agent_id: agentParam, start_from, start_to },
          controller.signal,
        ),
        analyticsService.getAgentsMetrics(
          project.id,
          { start_from, start_to },
          controller.signal,
        ),
      ]);
      if (controller.signal.aborted || reqId !== requestIdRef.current) return;
      setSummary(sumRes);
      setTrends(trendRes);
      setAgentsMetrics(agentRes);
    } catch (err) {
      if (isAbortError(err) || controller.signal.aborted || reqId !== requestIdRef.current) {
        return;
      }
      setAnalyticsError(
        err instanceof ApiError ? err.message : "Unable to load project analytics.",
      );
    } finally {
      if (reqId === requestIdRef.current && !controller.signal.aborted) {
        setLoadingAnalytics(false);
      }
    }
  }, [project.id, dateRange, analyticsAgentId]);

  useEffect(() => {
    void loadAnalytics();
    return () => {
      abortRef.current?.abort();
    };
  }, [loadAnalytics]);

  const agentMetricsColumns: DataTableColumn<AgentMetricsItem>[] = [
    {
      key: "agent_name",
      header: "Agent",
      render: (row) => (
        <div>
          <p className="font-medium text-white">{row.agent_name}</p>
          <div className="mt-0.5 flex items-center gap-1.5">
            <Badge variant="neutral" className="text-[10px]">
              {row.framework}
            </Badge>
            <StatusBadge
              status={row.is_active ? "active" : "inactive"}
              className="text-[10px]"
            />
          </div>
        </div>
      ),
    },
    {
      key: "trace_count",
      header: "Traces",
      align: "right",
      render: (row) => <span className="font-mono text-xs text-white">{row.trace_count}</span>,
    },
    {
      key: "completed_count",
      header: "Completed",
      align: "right",
      render: (row) => (
        <span className="font-mono text-xs text-emerald-300">{row.completed_count}</span>
      ),
    },
    {
      key: "failed_count",
      header: "Failed",
      align: "right",
      render: (row) => (
        <span className="font-mono text-xs text-rose-300">{row.failed_count}</span>
      ),
    },
    {
      key: "running_count",
      header: "Running",
      align: "right",
      render: (row) => (
        <span className="font-mono text-xs text-sky-300">{row.running_count}</span>
      ),
    },
    {
      key: "avg_latency_ms",
      header: "Avg Latency",
      align: "right",
      render: (row) => (
        <span className="font-mono text-xs text-slate-200">
          {formatLatencyNumber(row.avg_latency_ms)}
        </span>
      ),
    },
    {
      key: "last_trace_at",
      header: "Last Execution",
      render: (row) => (
        <span className="text-xs text-slate-400">{formatTimestamp(row.last_trace_at)}</span>
      ),
    },
  ];

  const currentBucket: AnalyticsBucket = dateRange === "24h" ? "hour" : "day";
  const trendItems = trends?.items ?? [];
  const agentOptions = agentsMetrics?.items ?? [];
  const isEmpty = !loadingAnalytics && !analyticsError && summary?.traces?.total === 0;

  return (
    <div className="space-y-6">
      <PageHeader
        title={project.name}
        description={
          project.description || "Evaluation, observability, and governance workspace."
        }
        badge={role ? <StatusBadge status={role} /> : undefined}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="secondary"
              size="sm"
              loading={loadingAnalytics}
              onClick={() => void loadAnalytics()}
            >
              Refresh
            </Button>
            <Button variant="primary" size="sm" onClick={onCreateProject}>
              New project
            </Button>
          </div>
        }
      />

      {/* Shared Analytics Filter Bar */}
      <div className="flex flex-wrap items-end justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Date range">
          {(
            [
              { id: "24h", label: "24 hours" },
              { id: "7d", label: "7 days" },
              { id: "30d", label: "30 days" },
              { id: "all", label: "All time" },
            ] as const
          ).map((opt) => (
            <Button
              key={opt.id}
              variant={dateRange === opt.id ? "primary" : "secondary"}
              size="sm"
              onClick={() => setDateRange(opt.id)}
            >
              {opt.label}
            </Button>
          ))}
        </div>

        <div className="w-full max-w-xs">
          <Select
            id="overview-agent-filter"
            label="Filter by agent"
            value={analyticsAgentId}
            onChange={(e) => setAnalyticsAgentId(e.target.value)}
            options={[
              { value: "", label: "All agents" },
              ...agentOptions.map((a) => ({ value: a.agent_id, label: a.agent_name })),
            ]}
          />
        </div>
      </div>

      {analyticsError && (
        <ErrorBanner
          title="Unable to load analytics"
          message={analyticsError}
          onRetry={() => void loadAnalytics()}
        />
      )}

      {/* KPI Cards */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <MetricCard
          loading={loadingAnalytics}
          label="Total Traces"
          value={summary ? String(summary.traces.total) : "—"}
          subtitle={
            summary
              ? `${summary.traces.completed} completed • ${summary.traces.failed} failed • ${summary.traces.running} running`
              : undefined
          }
        />
        <MetricCard
          loading={loadingAnalytics}
          label="Success Rate"
          value={formatRate(summary?.traces.success_rate)}
          subtitle={
            summary ? `${summary.traces.terminal_count} terminal trace(s)` : undefined
          }
        />
        <MetricCard
          loading={loadingAnalytics}
          label="Avg Latency"
          value={formatLatencyNumber(summary?.latency_ms.avg)}
          subtitle={
            summary ? `${summary.latency_ms.sample_count} sample(s)` : undefined
          }
        />
        <MetricCard
          loading={loadingAnalytics}
          label="P50 / P95 Latency"
          value={
            summary
              ? `${formatLatencyNumber(summary.latency_ms.p50)} / ${formatLatencyNumber(summary.latency_ms.p95)}`
              : "—"
          }
          subtitle="Median / 95th percentile"
        />
        <MetricCard
          loading={loadingAnalytics}
          label="Total Tokens"
          value={summary ? summary.tokens.total_tokens.toLocaleString() : "—"}
          subtitle={
            summary
              ? `${summary.tokens.input_tokens.toLocaleString()} in • ${summary.tokens.output_tokens.toLocaleString()} out`
              : undefined
          }
        />
        <MetricCard
          loading={loadingAnalytics}
          label="Estimated Cost"
          value={formatNullableCost(summary?.cost.total_estimated_cost)}
          subtitle={
            summary
              ? `${summary.cost.priced_call_count} / ${summary.cost.total_call_count} calls priced`
              : undefined
          }
        />
        <MetricCard
          loading={loadingAnalytics}
          label="Tool Failure Rate"
          value={formatRate(summary?.tool_calls.failure_rate)}
          subtitle={
            summary
              ? `${summary.tool_calls.failed} / ${summary.tool_calls.terminal_count} terminal calls failed`
              : undefined
          }
        />
        <MetricCard
          loading={loadingAnalytics}
          label="Avg Evaluation Score"
          value={summary?.evaluations.avg_overall_score ?? "—"}
          subtitle={
            summary
              ? `${summary.evaluations.scored_run_count} / ${summary.evaluations.run_count} runs scored`
              : undefined
          }
        />
      </div>

      {isEmpty ? (
        <EmptyState
          title="No traces in the selected range"
          description="Submit execution traces via a scoped agent API key or choose a wider date range to populate trend charts."
        />
      ) : (
        !loadingAnalytics &&
        !analyticsError && (
          <div className="grid gap-4 lg:grid-cols-2">
            <TraceVolumeChart items={trendItems} bucket={currentBucket} />
            <LatencyChart items={trendItems} bucket={currentBucket} />
            <TokenUsageChart items={trendItems} bucket={currentBucket} />
            <EvaluationScoreChart items={trendItems} bucket={currentBucket} />
          </div>
        )
      )}

      {/* Agent Performance Table */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white">Agent Performance</h2>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => onNavigate(projectSectionPath(project.id, "agents"))}
          >
            Manage agents
          </Button>
        </div>
        <DataTable
          ariaLabel="Agent performance"
          columns={agentMetricsColumns}
          rows={agentOptions}
          rowKey={(row) => row.agent_id}
          loading={loadingAnalytics}
          emptyTitle="No agents registered"
          emptyDescription="Register an agent to track execution metrics."
        />
      </div>

      {/* Role Access Card */}
      <Card padding="lg">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-white">Your Project Access</h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Only projects where your account holds membership are shown.
            </p>
          </div>
          <StatusBadge status={role ?? "unknown"} />
        </div>

        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-4">
            <p className="text-xs font-semibold text-slate-300 uppercase">Observability</p>
            <p className="mt-1 text-xs text-slate-400">
              Read-only access to agents, traces, spans, and evaluation results.
            </p>
          </div>

          {hasMinRole(role, "member") && (
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 p-4">
              <p className="text-xs font-semibold text-emerald-300 uppercase">Member Actions</p>
              <p className="mt-1 text-xs text-slate-300">
                Register/update agents and execute evaluations against traces.
              </p>
            </div>
          )}

          {hasMinRole(role, "admin") && (
            <div className="rounded-lg border border-indigo-500/30 bg-indigo-950/20 p-4">
              <p className="text-xs font-semibold text-indigo-300 uppercase">Admin Controls</p>
              <p className="mt-1 text-xs text-slate-300">
                Manage evaluation definitions, agent status, members, and agent API keys.
              </p>
            </div>
          )}

          {hasMinRole(role, "owner") && (
            <div className="rounded-lg border border-sky-500/30 bg-sky-950/20 p-4">
              <p className="text-xs font-semibold text-sky-300 uppercase">Owner Controls</p>
              <p className="mt-1 text-xs text-slate-300">
                Manage role changes, member removal, agent deletion, and project deletion.
              </p>
            </div>
          )}
        </div>

        <p className="mt-4 text-xs text-slate-500">
          Role-based visibility is for UX convenience only. All permissions are enforced
          authoritatively by the TrustLayer backend API.
        </p>
      </Card>
    </div>
  );
}
