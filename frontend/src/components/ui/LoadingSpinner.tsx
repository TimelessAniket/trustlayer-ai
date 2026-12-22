export interface LoadingSpinnerProps {
  size?: "sm" | "md" | "lg";
  label?: string;
  className?: string;
}

const SIZE_CLASSES = {
  sm: "h-4 w-4 border-2",
  md: "h-5 w-5 border-2",
  lg: "h-8 w-8 border-2",
};

export function LoadingSpinner({ size = "md", label, className = "" }: LoadingSpinnerProps) {
  return (
    <div role="status" className={`inline-flex items-center gap-2.5 text-slate-400 ${className}`}>
      <span
        aria-hidden="true"
        className={`animate-spin rounded-full border-slate-700 border-t-sky-400 ${SIZE_CLASSES[size]}`}
      />
      {label ? (
        <span className="text-xs font-medium">{label}</span>
      ) : (
        <span className="sr-only">Loading</span>
      )}
    </div>
  );
}
