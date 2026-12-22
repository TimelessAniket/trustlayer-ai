import { Button } from "./Button";

export interface ErrorBannerProps {
  message: string;
  title?: string;
  onRetry?: () => void;
  className?: string;
}

export function ErrorBanner({
  message,
  title = "Something went wrong",
  onRetry,
  className = "",
}: ErrorBannerProps) {
  return (
    <div
      role="alert"
      className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-sm text-rose-200 ${className}`}
    >
      <div>
        <p className="font-semibold text-rose-100">{title}</p>
        <p className="mt-0.5 text-xs text-rose-200/90">{message}</p>
      </div>
      {onRetry && (
        <Button variant="danger" size="sm" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}
