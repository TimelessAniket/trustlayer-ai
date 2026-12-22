import type { SpanNode } from "../../types/trace";
import { EmptyState } from "../ui/EmptyState";
import { SpanTreeNode } from "./SpanTreeNode";
import { computeTraceDurationMs, parseTimestampMs } from "./traceFormatters";

export interface SpanTreeProps {
  spans: SpanNode[];
  traceStartTime: string;
  traceEndTime: string | null;
  traceTotalLatencyMs: number | null;
}

export function SpanTree({
  spans,
  traceStartTime,
  traceEndTime,
  traceTotalLatencyMs,
}: SpanTreeProps) {
  if (!spans || spans.length === 0) {
    return (
      <EmptyState
        title="No spans recorded"
        description="This trace does not contain any captured span records."
      />
    );
  }

  const traceStartMs = parseTimestampMs(traceStartTime);
  const traceDurationMs = computeTraceDurationMs(
    traceStartTime,
    traceEndTime,
    traceTotalLatencyMs,
  );

  return (
    <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900/50">
      <div className="hidden grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)_auto] gap-3 border-b border-slate-800 bg-slate-900/80 px-4 py-2.5 text-xs font-semibold tracking-wider text-slate-400 uppercase md:grid">
        <span>Span</span>
        <span>Relative Timeline</span>
        <span className="text-right">Payload</span>
      </div>
      <ul className="m-0 p-0" aria-label="Trace span tree">
        {spans.map((span) => (
          <SpanTreeNode
            key={span.id}
            node={span}
            depth={0}
            traceStartMs={traceStartMs}
            traceDurationMs={traceDurationMs}
          />
        ))}
      </ul>
    </div>
  );
}
