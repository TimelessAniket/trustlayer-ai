import { Skeleton } from "./Skeleton";

export interface MetricCardProps {
  label: string;
  value: string;
  subtitle?: string;
  loading?: boolean;
}

export function MetricCard({ label, value, subtitle, loading = false }: MetricCardProps) {
  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4 shadow-md">
      <p className="text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
        {label}
      </p>
      {loading ? (
        <div className="mt-2 space-y-2">
          <Skeleton className="h-7 w-24" />
          <Skeleton className="h-3 w-32" />
        </div>
      ) : (
        <>
          <p className="mt-1.5 font-mono text-2xl font-semibold tracking-tight text-white">
            {value}
          </p>
          {subtitle && <p className="mt-1 text-xs text-slate-400">{subtitle}</p>}
        </>
      )}
    </div>
  );
}
