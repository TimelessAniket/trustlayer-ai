import { useCallback, useEffect, useState } from "react";

import { ApiError } from "../../services/api";
import { evaluationService } from "../../services/evaluationService";
import type {
  EvaluationCategory,
  EvaluationResult,
  EvaluationRunDetail,
  EvaluationStatus,
} from "../../types/evaluation";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";
import { DataTable } from "../ui/DataTable";
import type { DataTableColumn } from "../ui/DataTable";
import { ErrorBanner } from "../ui/ErrorBanner";
import { Input } from "../ui/Input";
import { JsonViewer } from "../ui/JsonViewer";
import { LoadingSpinner } from "../ui/LoadingSpinner";
import { Modal } from "../ui/Modal";
import { Pagination } from "../ui/Pagination";
import { Select } from "../ui/Select";
import { StatusBadge } from "../ui/StatusBadge";

const PAGE_LIMIT = 20;

export interface EvaluationRunDetailModalProps {
  runId: string | null;
  onClose: () => void;
}

export function EvaluationRunDetailModal({
  runId,
  onClose,
}: EvaluationRunDetailModalProps) {
  const [detail, setDetail] = useState<EvaluationRunDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const [results, setResults] = useState<EvaluationResult[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loadingResults, setLoadingResults] = useState(false);
  const [statusFilter, setStatusFilter] = useState<"" | EvaluationStatus>("");
  const [categoryFilter, setCategoryFilter] = useState<"" | EvaluationCategory>("");
  const [metricFilter, setMetricFilter] = useState("");
  const [showSnapshot, setShowSnapshot] = useState(false);

  const loadDetail = useCallback(async () => {
    if (!runId) return;
    setLoadingDetail(true);
    setDetailError(null);
    try {
      const data = await evaluationService.getRun(runId);
      setDetail(data);
    } catch (err) {
      setDetailError(err instanceof ApiError ? err.message : "Unable to load evaluation run.");
    } finally {
      setLoadingDetail(false);
    }
  }, [runId]);

  const loadResults = useCallback(async () => {
    if (!runId) return;
    setLoadingResults(true);
    try {
      const res = await evaluationService.listRunResults(runId, {
        status: statusFilter || undefined,
        category: categoryFilter || undefined,
        metric_name: metricFilter.trim() || undefined,
        limit: PAGE_LIMIT,
        offset,
      });
      setResults(res.items);
      setTotal(res.total);
    } catch {
      setResults([]);
      setTotal(0);
    } finally {
      setLoadingResults(false);
    }
  }, [runId, statusFilter, categoryFilter, metricFilter, offset]);

  useEffect(() => {
    if (!runId) {
      setDetail(null);
      setResults([]);
      setShowSnapshot(false);
      return;
    }
    setOffset(0);
    setStatusFilter("");
    setCategoryFilter("");
    setMetricFilter("");
    void loadDetail();
  }, [runId, loadDetail]);

  useEffect(() => {
    if (runId) {
      void loadResults();
    }
  }, [runId, loadResults]);

  const columns: DataTableColumn<EvaluationResult>[] = [
    {
      key: "metric_name",
      header: "Metric",
      render: (row) => (
        <div>
          <p className="font-mono text-xs font-medium text-white">{row.metric_name}</p>
          {row.category && <p className="text-[11px] text-slate-400">{row.category}</p>}
        </div>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (row) => <StatusBadge status={row.status} className="text-[10px]" />,
    },
    {
      key: "score",
      header: "Score",
      align: "right",
      render: (row) => (
        <span className="font-mono text-xs text-white">{row.score ?? "—"}</span>
      ),
    },
    {
      key: "passed",
      header: "Passed",
      align: "center",
      render: (row) =>
        row.passed === null ? (
          <span className="text-xs text-slate-500">—</span>
        ) : (
          <Badge variant={row.passed ? "success" : "danger"}>
            {row.passed ? "Yes" : "No"}
          </Badge>
        ),
    },
    {
      key: "explanation",
      header: "Explanation",
      render: (row) => (
        <p className="max-w-sm text-xs text-slate-300">{row.explanation ?? "—"}</p>
      ),
    },
  ];

  const categoryEntries = Object.entries(detail?.category_scores ?? {});

  return (
    <Modal
      open={runId !== null}
      onClose={onClose}
      title="Evaluation Run Details"
      description={runId ? `Run ID: ${runId}` : undefined}
      maxWidthClass="max-w-4xl"
    >
      {loadingDetail ? (
        <div className="flex justify-center py-10">
          <LoadingSpinner label="Loading evaluation run..." />
        </div>
      ) : detailError || !detail ? (
        <ErrorBanner
          title="Unable to load run details"
          message={detailError ?? "Run not found."}
          onRetry={() => void loadDetail()}
        />
      ) : (
        <div className="max-h-[75vh] space-y-5 overflow-y-auto pr-1">
          <div className="grid gap-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4 text-xs sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <p className="text-slate-500">Status</p>
              <div className="mt-1">
                <StatusBadge status={detail.status} className="text-[10px]" />
              </div>
            </div>
            <div>
              <p className="text-slate-500">Overall Score</p>
              <p className="mt-1 font-mono text-sm font-semibold text-white">
                {detail.overall_score ?? "—"}
              </p>
            </div>
            <div>
              <p className="text-slate-500">Trace ID</p>
              <p className="mt-1 truncate font-mono text-slate-200">{detail.trace_id}</p>
            </div>
            <div>
              <p className="text-slate-500">Definition ID</p>
              <p className="mt-1 truncate font-mono text-slate-200">
                {detail.definition_id ?? "—"}
              </p>
            </div>
          </div>

          {detail.error_message && (
            <ErrorBanner title="Run error" message={detail.error_message} />
          )}

          {categoryEntries.length > 0 && (
            <div className="space-y-2">
              <h3 className="text-xs font-semibold tracking-wider text-slate-400 uppercase">
                Category Scores
              </h3>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {categoryEntries.map(([category, value]) => {
                  const display =
                    typeof value === "string" || typeof value === "number"
                      ? String(value)
                      : value && typeof value === "object" && "score" in value
                        ? String((value as Record<string, unknown>).score ?? "—")
                        : "—";
                  return (
                    <div
                      key={category}
                      className="rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2"
                    >
                      <p className="text-[11px] text-slate-400">{category}</p>
                      <p className="mt-0.5 font-mono text-sm font-semibold text-white">
                        {display}
                      </p>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <div className="space-y-3">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <h3 className="text-xs font-semibold tracking-wider text-slate-400 uppercase">
                Criterion Results
              </h3>
              <div className="flex flex-wrap items-end gap-2">
                <div className="w-40">
                  <Input
                    label="Metric"
                    placeholder="Exact metric"
                    value={metricFilter}
                    onChange={(e) => {
                      setMetricFilter(e.target.value);
                      setOffset(0);
                    }}
                  />
                </div>
                <div className="w-32">
                  <Select
                    label="Status"
                    value={statusFilter}
                    onChange={(e) => {
                      setStatusFilter(e.target.value as "" | EvaluationStatus);
                      setOffset(0);
                    }}
                    options={[
                      { value: "", label: "All" },
                      { value: "passed", label: "Passed" },
                      { value: "failed", label: "Failed" },
                      { value: "warning", label: "Warning" },
                      { value: "skipped", label: "Skipped" },
                      { value: "error", label: "Error" },
                    ]}
                  />
                </div>
                <div className="w-40">
                  <Select
                    label="Category"
                    value={categoryFilter}
                    onChange={(e) => {
                      setCategoryFilter(e.target.value as "" | EvaluationCategory);
                      setOffset(0);
                    }}
                    options={[
                      { value: "", label: "All" },
                      { value: "task_completion", label: "task_completion" },
                      { value: "response_correctness", label: "response_correctness" },
                      { value: "tool_accuracy", label: "tool_accuracy" },
                      { value: "security", label: "security" },
                      { value: "execution_quality", label: "execution_quality" },
                    ]}
                  />
                </div>
              </div>
            </div>

            <DataTable
              ariaLabel="Evaluation run results"
              columns={columns}
              rows={results}
              rowKey={(row) => row.id}
              loading={loadingResults}
              emptyTitle="No results match the current filter"
            />
            {!loadingResults && total > 0 && (
              <Pagination
                total={total}
                limit={PAGE_LIMIT}
                offset={offset}
                onPageChange={setOffset}
              />
            )}
          </div>

          <div className="border-t border-slate-800 pt-3">
            <Button
              variant="secondary"
              size="sm"
              aria-expanded={showSnapshot}
              onClick={() => setShowSnapshot((prev) => !prev)}
            >
              {showSnapshot ? "Hide definition snapshot" : "Show definition snapshot"}
            </Button>
            {showSnapshot && (
              <div className="mt-3">
                <JsonViewer title="Definition Snapshot" data={detail.definition_snapshot} />
              </div>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}
