import { formatLatency, parseTimestampMs } from "./traceFormatters";

export interface SpanTimelineBarProps {
  spanName: string;
  spanStatus: string;
  spanStartTime: string;
  spanEndTime: string | null;
  spanLatencyMs: number | null;
  traceStartMs: number | null;
  traceDurationMs: number | null;
}

const BAR_COLOR_BY_STATUS: Record<string, string> = {
  completed: "bg-emerald-500/80",
  running: "bg-sky-500/80",
  failed: "bg-rose-500/85",
};

export function SpanTimelineBar({
  spanName,
  spanStatus,
  spanStartTime,
  spanEndTime,
  spanLatencyMs,
  traceStartMs,
  traceDurationMs,
}: SpanTimelineBarProps) {
  const spanStartMs = parseTimestampMs(spanStartTime);
  const spanEndMs = parseTimestampMs(spanEndTime);

  const rawDuration =
    typeof spanLatencyMs === "number" && Number.isFinite(spanLatencyMs) && spanLatencyMs >= 0
      ? spanLatencyMs
      : spanStartMs !== null && spanEndMs !== null && spanEndMs >= spanStartMs
        ? spanEndMs - spanStartMs
        : null;

  const canRender =
    traceStartMs !== null &&
    traceDurationMs !== null &&
    traceDurationMs > 0 &&
    spanStartMs !== null &&
    rawDuration !== null;

  if (!canRender) {
    return (
      <div className="flex items-center gap-2">
        <div
          aria-label={`${spanName} timeline unavailable`}
          className="h-2.5 w-full rounded-full bg-slate-800/70"
          title="Timing data unavailable for relative alignment"
        />
        <span className="w-16 shrink-0 text-right font-mono text-[11px] text-slate-500">
          {formatLatency(rawDuration)}
        </span>
      </div>
    );
  }

  const relativeStart = Math.max(0, spanStartMs - traceStartMs);
  const leftPct = Math.min(100, (relativeStart / traceDurationMs) * 100);
  const maxWidthPct = Math.max(0, 100 - leftPct);
  const computedWidth =
    rawDuration === 0 ? 1 : Math.max(1.5, (rawDuration / traceDurationMs) * 100);
  const widthPct = Math.min(maxWidthPct, computedWidth);

  const statusKey = spanStatus.trim().toLowerCase();
  const barColor = BAR_COLOR_BY_STATUS[statusKey] ?? "bg-slate-400/70";
  const tooltip = `${spanName} • status: ${spanStatus} • offset: ${relativeStart} ms • duration: ${formatLatency(rawDuration)}`;

  return (
    <div className="flex items-center gap-2">
      <div
        className="relative h-2.5 w-full overflow-hidden rounded-full bg-slate-800/80"
        title={tooltip}
      >
        <div
          data-testid="span-timeline-fill"
          className={`absolute top-0 bottom-0 rounded-full ${barColor}`}
          style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
        />
      </div>
      <span className="w-16 shrink-0 text-right font-mono text-[11px] text-slate-300">
        {formatLatency(rawDuration)}
      </span>
    </div>
  );
}
