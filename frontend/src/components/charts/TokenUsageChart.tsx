import type { AnalyticsBucket, AnalyticsTrendPoint } from "../../types/analytics";
import { Card } from "../ui/Card";
import { EmptyState } from "../ui/EmptyState";

export interface TokenUsageChartProps {
  items: AnalyticsTrendPoint[];
  bucket: AnalyticsBucket;
}

function formatBucketLabel(iso: string, bucket: AnalyticsBucket): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return bucket === "hour"
    ? d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

export function TokenUsageChart({ items, bucket }: TokenUsageChartProps) {
  const hasTokens = items.some((item) => item.total_tokens > 0);
  if (!hasTokens) {
    return (
      <Card padding="md">
        <h3 className="mb-3 text-sm font-semibold text-white">Token Usage</h3>
        <EmptyState
          title="No token usage recorded"
          description="No LLM token counts were recorded for this range."
        />
      </Card>
    );
  }

  const maxTokens = Math.max(1, ...items.map((item) => item.total_tokens));

  return (
    <Card padding="md">
      <div className="mb-4 flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-white">Token Usage</h3>
        <span className="font-mono text-[11px] text-slate-400">
          max: {maxTokens.toLocaleString()}
        </span>
      </div>

      <div
        role="img"
        aria-label={`Token usage chart across ${items.length} ${bucket} bucket(s)`}
        className="flex h-40 items-end gap-2"
      >
        {items.map((item) => {
          const pct = item.total_tokens > 0 ? Math.max(4, (item.total_tokens / maxTokens) * 100) : 0;
          const label = formatBucketLabel(item.bucket_start, bucket);
          return (
            <div
              key={item.bucket_start}
              className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1"
              title={`${label}: ${item.total_tokens.toLocaleString()} tokens`}
            >
              <div
                className="w-full max-w-10 rounded-t-sm bg-indigo-500/80"
                style={{ height: `${pct}%` }}
              />
              <span className="max-w-full truncate text-[10px] text-slate-500">{label}</span>
            </div>
          );
        })}
      </div>
    </Card>
  );
}
