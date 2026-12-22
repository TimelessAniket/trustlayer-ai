import { useCallback, useEffect, useState } from "react";

import { EvaluationRunDetailModal } from "../components/evaluations/EvaluationRunDetailModal";
import { RunEvaluationModal } from "../components/evaluations/RunEvaluationModal";
import { PageHeader } from "../components/layout/PageHeader";
import { LLMCallsTable } from "../components/traces/LLMCallsTable";
import { SpanTree } from "../components/traces/SpanTree";
import { ToolCallsTable } from "../components/traces/ToolCallsTable";
import { formatLatency, formatTimestamp } from "../components/traces/traceFormatters";
import { Button } from "../components/ui/Button";
import { Card } from "../components/ui/Card";
import { CopyButton } from "../components/ui/CopyButton";
import { DataTable } from "../components/ui/DataTable";
import type { DataTableColumn } from "../components/ui/DataTable";
import { EmptyState } from "../components/ui/EmptyState";
import { ErrorBanner } from "../components/ui/ErrorBanner";
import { JsonViewer } from "../components/ui/JsonViewer";
import { LoadingSpinner } from "../components/ui/LoadingSpinner";
import { StatusBadge } from "../components/ui/StatusBadge";
import { Tabs } from "../components/ui/Tabs";
import { projectSectionPath } from "../lib/router";
import { agentService } from "../services/agentService";
import { ApiError } from "../services/api";
import { evaluationService } from "../services/evaluationService";
import { traceService } from "../services/traceService";
import type { EvaluationRunSummary } from "../types/evaluation";
import { hasMinRole } from "../types/project";
import type { ProjectRole } from "../types/project";
import type { SpanNode, TraceDetail } from "../types/trace";

type DetailTab = "overview" | "spans" | "llm-calls" | "tool-calls" | "raw-io";

export interface TraceDetailPageProps {
  projectId: string;
  traceId: string;
  role?: ProjectRole | null;
  onNavigate: (to: string) => void;
}

function PayloadSection({
  title,
  data,
}: {
  title: string;
  data: Record<string, unknown> | null | undefined;
}) {
  const [expanded, setExpanded] = useState(false);
  const isMissing = data === null || data === undefined;
  const isEmptyObject =
    !isMissing && typeof data === "object" && Object.keys(data).length === 0;

  return (
    <Card padding="md">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-white">{title}</h3>
          <p className="mt-0.5 text-xs text-slate-400">
            {isMissing
              ? "Not captured (privacy default or omitted during ingestion)."
              : isEmptyObject
                ? "Captured as an empty object ({})."
                : `${Object.keys(data).length} top-level field(s) captured.`}
          </p>
        </div>
        {!isMissing && (
          <Button
            variant="secondary"
            size="sm"
            aria-expanded={expanded}
            onClick={() => setExpanded((prev) => !prev)}
          >
            {expanded ? "Collapse payload" : "Expand payload"}
          </Button>
        )}
      </div>

      {!isMissing && expanded && (
        <div className="mt-3">
          <JsonViewer title={title} data={data} maxHeightClass="max-h-[32rem]" />
        </div>
      )}
    </Card>
  );
}

export function TraceDetailPage({
  projectId,
  traceId,
  role = null,
  onNavigate,
}: TraceDetailPageProps) {
  const canRunEvaluation = hasMinRole(role, "member");
  const [trace, setTrace] = useState<TraceDetail | null>(null);
  const [agentName, setAgentName] = useState<string | null>(null);
  const [spans, setSpans] = useState<SpanNode[]>([]);
  const [spanTotal, setSpanTotal] = useState(0);
  const [evalRuns, setEvalRuns] = useState<EvaluationRunSummary[]>([]);
  const [evalError, setEvalError] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [projectMismatch, setProjectMismatch] = useState(false);
  const [activeTab, setActiveTab] = useState<DetailTab>("overview");
  const [runModalOpen, setRunModalOpen] = useState(false);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);

  const loadTrace = useCallback(async () => {
    setLoading(true);
    setError(null);
    setProjectMismatch(false);
    setEvalError(null);
    try {
      const detail = await traceService.getTrace(traceId);
      if (detail.project_id !== projectId) {
        setTrace(null);
        setProjectMismatch(true);
        return;
      }
      setTrace(detail);

      // Load secondary resources independently so a partial failure never blocks the trace view.
      const [agentResult, spansResult, evalsResult] = await Promise.allSettled([
        agentService.getAgent(detail.agent_id),
        traceService.getTraceSpans(traceId),
        evaluationService.listRuns({ trace_id: traceId, limit: 20, offset: 0 }),
      ]);

      if (agentResult.status === "fulfilled") {
        setAgentName(agentResult.value.name);
      } else {
        setAgentName(null);
      }

      if (spansResult.status === "fulfilled") {
        setSpans(spansResult.value.items);
        setSpanTotal(spansResult.value.total);
      } else {
        setSpans([]);
        setSpanTotal(0);
      }

      if (evalsResult.status === "fulfilled") {
        setEvalRuns(evalsResult.value.items);
      } else {
        setEvalRuns([]);
        setEvalError("Unable to load evaluation runs for this trace.");
      }
    } catch (err) {
      setTrace(null);
      setError(err instanceof ApiError ? err.message : "Unable to load trace.");
    } finally {
      setLoading(false);
    }
  }, [projectId, traceId]);

  useEffect(() => {
    void loadTrace();
  }, [loadTrace]);

  const evalColumns: DataTableColumn<EvaluationRunSummary>[] = [
    {
      key: "id",
      header: "Run ID",
      render: (row) => <span className="font-mono text-xs text-slate-300">{row.id}</span>,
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
        <span className="font-mono text-xs text-white">
          {row.overall_score !== null ? row.overall_score : "—"}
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

  const backToTraces = () => onNavigate(projectSectionPath(projectId, "traces"));

  if (loading) {
    return (
      <div className="flex min-h-[40vh] items-center justify-center">
        <LoadingSpinner size="lg" label="Loading trace details..." />
      </div>
    );
  }

  if (projectMismatch) {
    return (
      <div className="space-y-4">
        <EmptyState
          title="Trace not found in this project"
          description="The requested trace does not belong to the active project."
          action={
            <Button variant="primary" size="sm" onClick={backToTraces}>
              Back to Traces
            </Button>
          }
        />
      </div>
    );
  }

  if (error || !trace) {
    return (
      <div className="space-y-4">
        <Button variant="secondary" size="sm" onClick={backToTraces}>
          Back to Traces
        </Button>
        <ErrorBanner
          title="Unable to load trace"
          message={error ?? "Trace not found."}
          onRetry={() => void loadTrace()}
        />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <nav aria-label="Breadcrumb" className="flex items-center gap-2 text-xs text-slate-400">
        <button
          type="button"
          onClick={backToTraces}
          className="hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-400"
        >
          Traces
        </button>
        <span aria-hidden="true">/</span>
        <span className="truncate font-mono text-slate-200">{trace.id}</span>
      </nav>

      <PageHeader
        title="Trace Detail"
        description={
          agentName
            ? `Agent: ${agentName}`
            : `Agent ID: ${trace.agent_id}`
        }
        badge={<StatusBadge status={trace.status} />}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {canRunEvaluation && (
              <Button variant="primary" size="sm" onClick={() => setRunModalOpen(true)}>
                Run evaluation
              </Button>
            )}
            <CopyButton value={trace.id} label="Copy Trace ID" />
            <Button variant="secondary" size="sm" onClick={() => void loadTrace()}>
              Refresh
            </Button>
          </div>
        }
      />

      {trace.error_message && (
        <ErrorBanner title="Execution error" message={trace.error_message} />
      )}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Card padding="sm">
          <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">
            Start Time
          </p>
          <p className="mt-1 text-xs font-medium text-white">
            {formatTimestamp(trace.start_time)}
          </p>
        </Card>
        <Card padding="sm">
          <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">
            Total Latency
          </p>
          <p className="mt-1 font-mono text-sm font-semibold text-white">
            {formatLatency(trace.total_latency_ms)}
          </p>
        </Card>
        <Card padding="sm">
          <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">
            Spans
          </p>
          <p className="mt-1 font-mono text-sm font-semibold text-white">{trace.span_count}</p>
        </Card>
        <Card padding="sm">
          <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">
            Evaluation Runs
          </p>
          <p className="mt-1 font-mono text-sm font-semibold text-white">
            {trace.evaluation_run_count}
          </p>
        </Card>
      </div>

      <Tabs<DetailTab>
        ariaLabel="Trace detail sections"
        activeId={activeTab}
        onChange={setActiveTab}
        items={[
          { id: "overview", label: "Overview" },
          { id: "spans", label: "Spans", count: spanTotal },
          { id: "llm-calls", label: "LLM Calls" },
          { id: "tool-calls", label: "Tool Calls" },
          { id: "raw-io", label: "Raw I/O" },
        ]}
      >
        {activeTab === "overview" && (
          <div className="space-y-6">
            <Card padding="md">
              <h2 className="text-sm font-semibold text-white">Execution Metadata</h2>
              <dl className="mt-3 grid gap-3 text-xs sm:grid-cols-2">
                <div>
                  <dt className="text-slate-500">Trace ID</dt>
                  <dd className="mt-0.5 font-mono text-slate-200">{trace.id}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">External Trace ID</dt>
                  <dd className="mt-0.5 font-mono text-slate-200">
                    {trace.external_trace_id ?? "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Agent ID</dt>
                  <dd className="mt-0.5 font-mono text-slate-200">{trace.agent_id}</dd>
                </div>
                <div>
                  <dt className="text-slate-500">Completed Time</dt>
                  <dd className="mt-0.5 text-slate-200">{formatTimestamp(trace.end_time)}</dd>
                </div>
              </dl>
            </Card>

            <div className="space-y-3">
              <h2 className="text-sm font-semibold text-white">Associated Evaluation Runs</h2>
              {evalError ? (
                <ErrorBanner title="Evaluation runs unavailable" message={evalError} />
              ) : (
                <DataTable
                  ariaLabel="Trace evaluation runs"
                  columns={evalColumns}
                  rows={evalRuns}
                  rowKey={(row) => row.id}
                  onRowClick={(row) => setSelectedRunId(row.id)}
                  emptyTitle="No evaluations run on this trace"
                  emptyDescription="Evaluation runs executed against this trace will appear here."
                />
              )}
            </div>
          </div>
        )}

        {activeTab === "spans" && (
          <SpanTree
            spans={spans}
            traceStartTime={trace.start_time}
            traceEndTime={trace.end_time}
            traceTotalLatencyMs={trace.total_latency_ms}
          />
        )}

        {activeTab === "llm-calls" && <LLMCallsTable traceId={trace.id} />}

        {activeTab === "tool-calls" && <ToolCallsTable traceId={trace.id} />}

        {activeTab === "raw-io" && (
          <div className="space-y-4">
            <p className="text-xs text-slate-400">
              Raw payloads are collapsed by default to avoid automatically expanding large or
              sensitive execution data.
            </p>
            <PayloadSection title="Input Data" data={trace.input_data} />
            <PayloadSection title="Output Data" data={trace.output_data} />
          </div>
        )}
      </Tabs>

      <RunEvaluationModal
        open={runModalOpen}
        projectId={projectId}
        defaultTraceId={trace.id}
        onClose={() => setRunModalOpen(false)}
        onCompleted={(run) => {
          setSelectedRunId(run.id);
          void loadTrace();
        }}
      />

      <EvaluationRunDetailModal
        runId={selectedRunId}
        onClose={() => setSelectedRunId(null)}
      />
    </div>
  );
}
