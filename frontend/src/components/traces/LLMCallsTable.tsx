import { useCallback, useEffect, useState } from "react";

import { ApiError } from "../../services/api";
import { traceService } from "../../services/traceService";
import type { LLMCall } from "../../types/trace";
import { DataTable } from "../ui/DataTable";
import type { DataTableColumn } from "../ui/DataTable";
import { ErrorBanner } from "../ui/ErrorBanner";
import { Pagination } from "../ui/Pagination";
import { formatLatency, formatNullableCost, formatTimestamp } from "./traceFormatters";

const PAGE_LIMIT = 20;

export interface LLMCallsTableProps {
  traceId: string;
}

export function LLMCallsTable({ traceId }: LLMCallsTableProps) {
  const [calls, setCalls] = useState<LLMCall[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadCalls = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await traceService.listTraceLLMCalls(traceId, {
        limit: PAGE_LIMIT,
        offset,
      });
      setCalls(response.items);
      setTotal(response.total);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to load LLM calls.");
    } finally {
      setLoading(false);
    }
  }, [traceId, offset]);

  useEffect(() => {
    void loadCalls();
  }, [loadCalls]);

  useEffect(() => {
    setOffset(0);
  }, [traceId]);

  const columns: DataTableColumn<LLMCall>[] = [
    {
      key: "provider",
      header: "Provider",
      render: (row) => <span className="font-medium text-white">{row.provider}</span>,
    },
    {
      key: "model_name",
      header: "Model",
      render: (row) => <span className="font-mono text-xs text-slate-300">{row.model_name}</span>,
    },
    {
      key: "input_tokens",
      header: "Input",
      align: "right",
      render: (row) => <span className="font-mono text-xs">{row.input_tokens}</span>,
    },
    {
      key: "output_tokens",
      header: "Output",
      align: "right",
      render: (row) => <span className="font-mono text-xs">{row.output_tokens}</span>,
    },
    {
      key: "total_tokens",
      header: "Total",
      align: "right",
      render: (row) => (
        <span className="font-mono text-xs font-semibold text-white">{row.total_tokens}</span>
      ),
    },
    {
      key: "estimated_cost",
      header: "Est. Cost",
      align: "right",
      render: (row) => (
        <span className="font-mono text-xs text-slate-300">
          {formatNullableCost(row.estimated_cost)}
        </span>
      ),
    },
    {
      key: "latency_ms",
      header: "Latency",
      align: "right",
      render: (row) => (
        <span className="font-mono text-xs text-slate-300">{formatLatency(row.latency_ms)}</span>
      ),
    },
    {
      key: "created_at",
      header: "Timestamp",
      render: (row) => (
        <span className="text-xs text-slate-400">{formatTimestamp(row.created_at)}</span>
      ),
    },
  ];

  if (error) {
    return (
      <ErrorBanner
        title="Unable to load LLM calls"
        message={error}
        onRetry={() => void loadCalls()}
      />
    );
  }

  return (
    <div className="space-y-3">
      <DataTable
        ariaLabel="Trace LLM calls"
        columns={columns}
        rows={calls}
        rowKey={(row) => row.id}
        loading={loading}
        emptyTitle="No LLM calls recorded"
        emptyDescription="No LLM call metadata was captured for this trace."
      />
      {!loading && total > 0 && (
        <Pagination
          total={total}
          limit={PAGE_LIMIT}
          offset={offset}
          onPageChange={setOffset}
        />
      )}
    </div>
  );
}
