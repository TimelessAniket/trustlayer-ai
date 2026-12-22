import type { AnalyticsBucket, AnalyticsTrendPoint } from "../../types/analytics";
import { Card } from "../ui/Card";
import { EmptyState } from "../ui/EmptyState";

export interface EvaluationScoreChartProps {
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

export function EvaluationScoreChart({ items, bucket }: EvaluationScoreChartProps) {
  const valid = items.filter((item) => item.avg_overall_score !== null);
  if (valid.length === 0) {
    return (
      <Card padding="md">
        <h3 className="mb-3 text-sm font-semibold text-white">Average Evaluation Score</h3>
        <EmptyState
          title="No scored evaluations"
          description="No evaluation runs with numeric overall scores exist for this range."
        />
      </Card>
    );
  }

  const width = 400;
  const height = 140;
  const padX = 24;
  const padY = 16;
  const chartW = width - padX * 2;
  const chartH = height - padY * 2;

  const coords = valid.map((item, idx) => {
    const score = Math.min(1, Math.max(0, Number(item.avg_overall_score)));
    const x = valid.length === 1 ? width / 2 : padX + (idx / (valid.length - 1)) * chartW;
    const y = padY + chartH - score * chartH;
    return { x, y, score, item };
  });

  const polyline = coords.map((c) => `${c.x},${c.y}`).join(" ");

  return (
    <Card padding="md">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-white">Average Evaluation Score</h3>
        <span className="font-mono text-[11px] text-slate-400">scale: 0.0–1.0</span>
      </div>

      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`Average evaluation score trend across ${valid.length} bucket(s)`}
        className="h-40 w-full"
      >
        <line x1={padX} y1={padY + chartH} x2={width - padX} y2={padY + chartH} stroke="#334155" strokeWidth={1} />
        <line x1={padX} y1={padY} x2={width - padX} y2={padY} stroke="#1e293b" strokeWidth={1} strokeDasharray="3 3" />
        <polyline fill="none" stroke="#34d399" strokeWidth={2} points={polyline} />
        {coords.map(({ x, y, item }) => (
          <circle key={item.bucket_start} cx={x} cy={y} r={3.5} fill="#34d399">
            <title>
              {formatBucketLabel(item.bucket_start, bucket)}: {item.avg_overall_score} (
              {item.scored_run_count} scored)
            </title>
          </circle>
        ))}
      </svg>
    </Card>
  );
}
