import { useState } from "react";

import type { SpanNode } from "../../types/trace";
import { Badge } from "../ui/Badge";
import { JsonViewer } from "../ui/JsonViewer";
import { StatusBadge } from "../ui/StatusBadge";
import { SpanTimelineBar } from "./SpanTimelineBar";
import { formatTimestamp } from "./traceFormatters";

const MAX_INDENT_DEPTH = 6;

export interface SpanTreeNodeProps {
  node: SpanNode;
  depth?: number;
  traceStartMs: number | null;
  traceDurationMs: number | null;
  defaultExpanded?: boolean;
}

export function SpanTreeNode({
  node,
  depth = 0,
  traceStartMs,
  traceDurationMs,
  defaultExpanded = true,
}: SpanTreeNodeProps) {
  const [expanded, setExpanded] = useState(defaultExpanded && depth < 4);
  const [showDetails, setShowDetails] = useState(false);

  const hasChildren = Array.isArray(node.children) && node.children.length > 0;
  const clampedDepth = Math.min(depth, MAX_INDENT_DEPTH);
  const errorText =
    node.metadata && typeof node.metadata.error === "string"
      ? node.metadata.error
      : node.metadata && typeof node.metadata.error_message === "string"
        ? node.metadata.error_message
        : null;

  return (
    <li className="list-none">
      <div
        style={{ paddingLeft: `${clampedDepth * 16 + 12}px` }}
        className="grid gap-3 border-b border-slate-800/80 py-3 pr-4 transition-colors hover:bg-slate-800/30 md:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)_auto] md:items-center"
      >
        <div className="flex min-w-0 items-start gap-2">
          {hasChildren ? (
            <button
              type="button"
              aria-expanded={expanded}
              aria-label={expanded ? `Collapse ${node.name}` : `Expand ${node.name}`}
              onClick={() => setExpanded((prev) => !prev)}
              className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded border border-slate-700 bg-slate-900 text-xs text-slate-300 hover:border-slate-500 hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-400"
            >
              {expanded ? "−" : "+"}
            </button>
          ) : (
            <span className="mt-0.5 inline-block h-5 w-5 shrink-0" aria-hidden="true" />
          )}

          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="truncate text-sm font-medium text-white">{node.name}</span>
              <Badge variant="neutral" className="text-[10px]">
                {node.span_type}
              </Badge>
              <StatusBadge status={node.status} className="text-[10px]" />
            </div>
            <p className="mt-0.5 font-mono text-[11px] text-slate-500">
              {node.id} • {formatTimestamp(node.start_time)}
            </p>
            {errorText && (
              <p className="mt-1 rounded border border-rose-500/30 bg-rose-950/40 px-2 py-1 text-xs text-rose-200">
                {errorText}
              </p>
            )}
          </div>
        </div>

        <SpanTimelineBar
          spanName={node.name}
          spanStatus={node.status}
          spanStartTime={node.start_time}
          spanEndTime={node.end_time}
          spanLatencyMs={node.latency_ms}
          traceStartMs={traceStartMs}
          traceDurationMs={traceDurationMs}
        />

        <div className="flex items-center justify-end">
          <button
            type="button"
            aria-expanded={showDetails}
            onClick={() => setShowDetails((prev) => !prev)}
            className="rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] font-medium text-slate-300 hover:border-slate-500 hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-400"
          >
            {showDetails ? "Hide details" : "Details"}
          </button>
        </div>
      </div>

      {showDetails && (
        <div
          style={{ paddingLeft: `${clampedDepth * 16 + 36}px` }}
          className="grid gap-3 border-b border-slate-800/80 bg-slate-950/50 py-3 pr-4 lg:grid-cols-3"
        >
          <JsonViewer title="Input" data={node.input_data} emptyLabel="Not captured" />
          <JsonViewer title="Output" data={node.output_data} emptyLabel="Not captured" />
          <JsonViewer title="Metadata" data={node.metadata} emptyLabel="None" />
        </div>
      )}

      {hasChildren && expanded && (
        <ul className="m-0 p-0">
          {node.children.map((child) => (
            <SpanTreeNode
              key={child.id}
              node={child}
              depth={depth + 1}
              traceStartMs={traceStartMs}
              traceDurationMs={traceDurationMs}
              defaultExpanded={defaultExpanded}
            />
          ))}
        </ul>
      )}
    </li>
  );
}
