import type { AnalyticsBucket, AnalyticsTrendPoint } from "../../types/analytics";
import { Card } from "../ui/Card";
import { EmptyState } from "../ui/EmptyState";

export interface TraceVolumeChartProps {
  items: AnalyticsTrendPoint[];
  bucket: AnalyticsBucket;
}

function formatBucketLabel(iso: string, bucket: AnalyticsBucket): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  if (bucket === "hour") {
    return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  }
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function TraceVolumeChart({ items, bucket }: TraceVolumeChartProps) {
  if (items.length === 0) {
    return (
      <Card padding="md">
        <h3 className="mb-3 text-sm font-semibold text-white">Trace Volume & Status</h3>
        <EmptyState
          title="No trend data"
          description="No traces fall within the selected range."
        />
      </Card>
    );
  }

  const maxTotal = Math.max(1, ...items.map((item) => item.trace_count));

  return (
    <Card padding="md">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-white">Trace Volume & Status</h3>
        <div className="flex items-center gap-3 text-[11px] text-slate-400">
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-xs bg-emerald-500" aria-hidden="true" />
            Completed
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-xs bg-rose-500" aria-hidden="true" />
            Failed
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-xs bg-sky-500" aria-hidden="true" />
            Running
          </span>
        </div>
      </div>

      <div
        role="img"
        aria-label={`Trace volume chart across ${items.length} ${bucket} bucket(s)`}
        className="flex h-40 items-end gap-2"
      >
        {items.map((item) => {
          const totalPct = Math.max(4, (item.trace_count / maxTotal) * 100);
          const completedPct =
            item.trace_count > 0 ? (item.completed_count / item.trace_count) * 100 : 0;
          const failedPct =
            item.trace_count > 0 ? (item.failed_count / item.trace_count) * 100 : 0;
          const runningPct =
            item.trace_count > 0 ? (item.running_count / item.trace_count) * 100 : 0;
          const label = formatBucketLabel(item.bucket_start, bucket);
          const title = `${label}: ${item.trace_count} total (${item.completed_count} completed, ${item.failed_count} failed, ${item.running_count} running)`;
          return (
            <div
              key={item.bucket_start}
              className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1"
              title={title}
            >
              <div
                className="flex w-full max-w-10 flex-col-reverse overflow-hidden rounded-t-sm bg-slate-800/70"
                style={{ height: `${totalPct}%` }}
              >
                {completedPct > 0 && (
                  <div className="bg-emerald-500/85" style={{ height: `${completedPct}%` }} />
                )}
                {failedPct > 0 && (
                  <div className="bg-rose-500/85" style={{ height: `${failedPct}%` }} />
                )}
                {runningPct > 0 && (
                  <div className="bg-sky-500/85" style={{ height: `${runningPct}%` }} />
                )}
              </div>
              <span className="max-w-full truncate text-[10px] text-slate-500">{label}</span>
            </div>
          );
        })}
      </div>
    </Card>
  );
}
