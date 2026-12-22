import { useCallback, useEffect, useState } from "react";

import { ApiError } from "../../services/api";
import { traceService } from "../../services/traceService";
import type { ToolCall } from "../../types/trace";
import { EmptyState } from "../ui/EmptyState";
import { ErrorBanner } from "../ui/ErrorBanner";
import { JsonViewer } from "../ui/JsonViewer";
import { LoadingSpinner } from "../ui/LoadingSpinner";
import { Pagination } from "../ui/Pagination";
import { StatusBadge } from "../ui/StatusBadge";
import { formatLatency, formatTimestamp } from "./traceFormatters";

const PAGE_LIMIT = 20;

export interface ToolCallsTableProps {
  traceId: string;
}

export function ToolCallsTable({ traceId }: ToolCallsTableProps) {
  const [calls, setCalls] = useState<ToolCall[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const loadCalls = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await traceService.listTraceToolCalls(traceId, {
        limit: PAGE_LIMIT,
        offset,
      });
      setCalls(response.items);
      setTotal(response.total);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Unable to load tool calls.");
    } finally {
      setLoading(false);
    }
  }, [traceId, offset]);

  useEffect(() => {
    void loadCalls();
  }, [loadCalls]);

  useEffect(() => {
    setOffset(0);
    setExpandedId(null);
  }, [traceId]);

  if (loading) {
    return (
      <div className="flex items-center justify-center rounded-xl border border-slate-800 bg-slate-900/50 py-12">
        <LoadingSpinner label="Loading tool calls..." />
      </div>
    );
  }

  if (error) {
    return (
      <ErrorBanner
        title="Unable to load tool calls"
        message={error}
        onRetry={() => void loadCalls()}
      />
    );
  }

  if (calls.length === 0) {
    return (
      <EmptyState
        title="No tool calls recorded"
        description="Either no tools were invoked or tool-call capture was disabled for this execution."
      />
    );
  }

  return (
    <div className="space-y-3">
      <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/50">
        {calls.map((call) => {
          const isOpen = expandedId === call.id;
          const argsEmpty =
            call.arguments &&
            typeof call.arguments === "object" &&
            Object.keys(call.arguments).length === 0;
          return (
            <div key={call.id} className="border-b border-slate-800/80 last:border-b-0">
              <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 hover:bg-slate-800/30">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-sm font-medium text-white">
                      {call.tool_name}
                    </span>
                    <StatusBadge status={call.status} className="text-[10px]" />
                  </div>
                  <p className="mt-0.5 text-xs text-slate-400">
                    {formatTimestamp(call.created_at)} • Latency:{" "}
                    <span className="font-mono text-slate-300">
                      {formatLatency(call.latency_ms)}
                    </span>
                  </p>
                  {call.error_message && (
                    <p className="mt-1 rounded border border-rose-500/30 bg-rose-950/40 px-2 py-1 text-xs text-rose-200">
                      {call.error_message}
                    </p>
                  )}
                </div>
                <button
                  type="button"
                  aria-expanded={isOpen}
                  onClick={() => setExpandedId(isOpen ? null : call.id)}
                  className="rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs font-medium text-slate-300 hover:border-slate-500 hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-400"
                >
                  {isOpen ? "Hide payload" : "Inspect payload"}
                </button>
              </div>
              {isOpen && (
                <div className="grid gap-3 border-t border-slate-800/80 bg-slate-950/50 p-4 lg:grid-cols-2">
                  <JsonViewer
                    title="Arguments"
                    data={call.arguments}
                    emptyLabel={argsEmpty ? "Empty arguments" : "Not captured"}
                  />
                  <JsonViewer
                    title="Result"
                    data={call.result}
                    emptyLabel="Not captured"
                  />
                </div>
              )}
            </div>
          );
        })}
      </div>

      {total > 0 && (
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
